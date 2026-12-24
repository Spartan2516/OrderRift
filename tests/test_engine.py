from __future__ import annotations

import copy
import random
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from conftest import make_workflow, set_action
from orderrift import (
    OrderRiftError,
    Simulator,
    ToolArgs,
    ToolContext,
    ToolCrashError,
    ToolError,
    ToolRegistry,
    WorkflowError,
    builtin_registry,
    run_schedule,
)
from orderrift.examples import example_names, load_example
from orderrift.tools import load_tools


class ListArgs(ToolArgs):
    items: list[int]


@pytest.fixture
def hostile() -> ToolRegistry:
    """Tools that misbehave in ways the engine must contain."""
    registry = builtin_registry()

    @registry.tool("mutate.everything", ListArgs)
    def mutate(ctx: ToolContext, args: ListArgs) -> Any:
        args.items.append(99)
        box = ctx.read("/box")
        box["leaked"] = True
        payload = {"n": 1}
        ctx.emit("out", payload)
        payload["n"] = 2
        value = {"v": 1}
        ctx.write("/written", value)
        value["v"] = 2
        return args.items

    @registry.tool("fail.after.writing")
    def fail(ctx: ToolContext, args: ToolArgs) -> Any:
        ctx.write("/box/partial", True)
        ctx.emit("out", "partial")
        raise ToolError("declined")

    @registry.tool("crash")
    def crash(ctx: ToolContext, args: ToolArgs) -> Any:
        return 1 / 0

    @registry.tool("return.object")
    def not_json(ctx: ToolContext, args: ToolArgs) -> Any:
        return object()

    return registry


def test_tools_cannot_leak_mutations_between_runs(hostile: ToolRegistry) -> None:
    workflow = make_workflow(
        {"id": "m", "tool": "mutate.everything", "args": {"items": [1]}},
        initial_state={"box": {"a": 1}},
    )
    before = copy.deepcopy(workflow.model_dump())
    simulator = Simulator(workflow, hostile)
    for _ in range(2):
        simulator._trail = simulator._trail[:1]  # force a real re-run
        run = simulator.execute(("m",))
        assert run.state == {"box": {"a": 1}, "written": {"v": 1}}
        assert run.effects[0].payload == {"n": 1}
        assert run.steps[0].result == [1, 99]
    assert workflow.model_dump() == before


def test_failed_actions_are_atomic_and_skip_their_dependents(hostile: ToolRegistry) -> None:
    workflow = make_workflow(
        {"id": "f", "tool": "fail.after.writing"},
        set_action("child", "/child", 1, "f"),
        set_action("grandchild", "/grandchild", 1, "child"),
        set_action("other", "/other", 1),
        initial_state={"box": {}},
    )
    run = run_schedule(workflow, hostile, ("f", "child", "grandchild", "other"))
    assert [s.status for s in run.steps] == ["failed", "skipped", "skipped", "ok"]
    assert run.state == {"box": {}, "other": 1}
    assert run.effects == ()
    assert run.step("f").error == "declined"


@pytest.mark.parametrize("tool", ["crash", "return.object"])
def test_unexpected_exceptions_are_not_mistaken_for_modeled_failures(
    hostile: ToolRegistry, tool: str
) -> None:
    with pytest.raises(ToolCrashError, match=f"tool '{tool}' crashed in action 'c'"):
        run_schedule(make_workflow({"id": "c", "tool": tool}), hostile, ("c",))


def test_results_flow_through_references(registry: ToolRegistry) -> None:
    workflow = make_workflow(
        {"id": "get", "tool": "state.get", "args": {"path": "/user"}},
        {
            "id": "put",
            "tool": "state.set",
            "args": {"path": "/copy", "value": [{"$result": "get", "path": "/name"}, "x"]},
            "depends_on": ["get"],
        },
        initial_state={"user": {"name": "ada"}},
    )
    assert run_schedule(workflow, registry, ("get", "put")).state["copy"] == ["ada", "x"]


def test_unresolvable_or_mistyped_references_are_modeled_failures(registry: ToolRegistry) -> None:
    get = {"id": "get", "tool": "state.get", "args": {"path": "/user"}}
    missing = {
        "id": "put",
        "tool": "state.set",
        "args": {"path": "/copy", "value": {"$result": "get", "path": "/nope"}},
        "depends_on": ["get"],
    }
    mistyped = {**missing, "args": {"path": {"$result": "get"}, "value": 1}}
    for action, message in ((missing, "cannot resolve"), (mistyped, "invalid arguments")):
        workflow = make_workflow(get, action, initial_state={"user": {"name": "ada"}})
        step = run_schedule(workflow, registry, ("get", "put")).step("put")
        assert step.status == "failed"
        assert message in step.error


@pytest.mark.parametrize(
    ("action", "message"),
    [
        ({"id": "a", "tool": "no.such.tool"}, "unknown tool 'no.such.tool'"),
        ({"id": "a", "tool": "state.set", "args": {"path": "/x"}}, "value: Field required"),
        (
            {"id": "a", "tool": "state.get", "args": {"path": "/x", "extra": 1}},
            "extra: Extra inputs",
        ),
        (
            {"id": "a", "tool": "invoice.update", "args": {"invoice_id": "I", "amount_cents": "5"}},
            "valid integer",
        ),
    ],
)
def test_binding_problems_surface_before_execution(
    registry: ToolRegistry, action: dict[str, Any], message: str
) -> None:
    with pytest.raises(WorkflowError, match=message):
        Simulator(make_workflow(action), registry)


def test_malformed_references_are_rejected(registry: ToolRegistry) -> None:
    workflow = make_workflow(
        set_action("a", "/x", 1),
        set_action("b", "/y", {"$result": "a", "pth": "/typo"}, "a"),
    )
    with pytest.raises(WorkflowError, match="a reference must be"):
        Simulator(workflow, registry)


@given(st.sampled_from(example_names()), st.integers())
def test_checkpoint_reuse_matches_running_from_scratch(name: str, seed: int) -> None:
    """The prefix-sharing optimization must be invisible."""
    workflow, registry = load_example(name), builtin_registry()
    shared = Simulator(workflow, registry)
    rng = random.Random(seed)
    counts = shared.graph.completion_counts()
    for _ in range(6):
        schedule = shared.graph.sample(rng, counts)
        assert shared.execute(schedule) == run_schedule(workflow, registry, schedule)


def test_checkpoint_reuse_saves_work(registry: ToolRegistry) -> None:
    simulator = Simulator(load_example("independent-operations"), registry)
    schedules = list(simulator.graph.schedules())
    for schedule in schedules:
        simulator.execute(schedule)
    # One execution per edge of the prefix tree over 5 actions, not 5 per schedule.
    assert simulator.actions_executed == 5 + 20 + 60 + 120 + 120
    assert simulator.actions_executed < 5 * len(schedules)


def test_registry_rejects_duplicate_names() -> None:
    registry = builtin_registry()
    with pytest.raises(OrderRiftError, match="already registered"):
        registry.tool("state.get")(lambda ctx, args: None)


def test_custom_tool_files(tmp_path, registry: ToolRegistry) -> None:
    good = tmp_path / "good.py"
    good.write_text("def register(r):\n    r.tool('custom.ping')(lambda ctx, args: 'pong')\n")
    load_tools(good, registry)
    run = run_schedule(make_workflow({"id": "p", "tool": "custom.ping"}), registry, ("p",))
    assert run.steps[0].result == "pong"

    empty = tmp_path / "empty.py"
    empty.write_text("")
    broken = tmp_path / "broken.py"
    broken.write_text("raise RuntimeError('boom')")
    for file, message in (
        (empty, "does not define"),
        (broken, "boom"),
        (tmp_path / "missing.py", "cannot load"),
    ):
        with pytest.raises(OrderRiftError, match=message):
            load_tools(file, registry)


@pytest.mark.parametrize(
    ("tool", "args", "state", "error"),
    [
        ("state.increment", {"path": "/n"}, {"n": "x"}, "not an integer"),
        ("state.append", {"path": "/n", "value": 1}, {"n": 5}, "not a list"),
        (
            "inventory.adjust",
            {"sku": "S", "delta": -5},
            {"inventory": {"S": {"on_hand": 1}}},
            "insufficient stock",
        ),
        ("state.get", {"path": "/ghost"}, {}, "does not exist"),
    ],
)
def test_builtin_tools_reject_bad_state(
    registry: ToolRegistry, tool: str, args: dict[str, Any], state: dict[str, Any], error: str
) -> None:
    workflow = make_workflow({"id": "a", "tool": tool, "args": args}, initial_state=state)
    step = run_schedule(workflow, registry, ("a",)).steps[0]
    assert step.status == "failed"
    assert error in step.error


def test_context_records_reads_and_deletes() -> None:
    ctx = ToolContext("a", {"x": 1})
    assert ctx.read("/x") == 1
    assert ctx.read("/y", "fallback") == "fallback"
    ctx.delete("/x")
    assert ctx.state == {}
    assert [(r.path, r.exists) for r in ctx.reads] == [("/x", True), ("/y", False)]
    assert [(w.path, w.exists) for w in ctx.writes] == [("/x", False)]
