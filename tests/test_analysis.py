"""Comparison, exploration, assertions, repair and reports."""

from __future__ import annotations

from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from conftest import emit_action, make_workflow, set_action
from orderrift import (
    ExploreOptions,
    Graph,
    Report,
    ToolRegistry,
    analyze,
    builtin_registry,
    run_schedule,
)
from orderrift.compare import diff_values, differences, first_divergence
from orderrift.examples import example_names, load_example

UNSAFE = [
    "access-revoke-share",
    "document-approve-publish",
    "inventory-update-report",
    "invoice-update-send",
]


# -- bundled scenarios -----------------------------------------------------------------------


@pytest.mark.parametrize("name", UNSAFE)
def test_unsafe_examples_are_caught_and_their_corrections_hold(
    registry: ToolRegistry, name: str
) -> None:
    broken = load_example(name)
    before = analyze(broken, registry)
    after = analyze(load_example(f"{name}.fixed"), registry)
    assert before.verdict == "order_dependent"
    assert any(a.failed_schedules for a in before.assertions)
    assert after.verdict == "consistent"
    assert after.exploration.exhaustive
    assert not any(a.failed_schedules for a in after.assertions)

    # The shipped correction is exactly what the tool itself suggests and verifies.
    best = before.suggestions[0]
    assert best.status == "verified"
    suggested = broken.with_dependencies(tuple((d.before, d.after) for d in best.add_dependencies))
    fixed = load_example(f"{name}.fixed")
    assert [set(a.depends_on) for a in suggested.actions] == [
        set(a.depends_on) for a in fixed.actions
    ]


def test_every_unsafe_example_has_a_correction() -> None:
    names = set(example_names())
    originals = {n for n in names if not n.endswith(".fixed")} - {"independent-operations"}
    assert originals == {*UNSAFE, "release-pipeline"}
    assert {f"{n}.fixed" for n in originals} <= names


def test_invoice_race_is_visible_only_in_effects(registry: ToolRegistry) -> None:
    """The headline case: identical final state, different email."""
    report = analyze(load_example("invoice-update-send"), registry)
    ce = report.counterexample
    assert ce is not None
    assert ce.a.final_state == ce.b.final_state
    assert [s.result for s in sorted(ce.a.steps, key=lambda s: s.action)] == [
        s.result for s in sorted(ce.b.steps, key=lambda s: s.action)
    ]
    assert {d.aspect for d in ce.differences} == {"effect"}
    assert (ce.differences[0].a, ce.differences[0].b) == (135000, 120000)


def test_commuting_writes_to_shared_state_are_not_flagged(registry: ToolRegistry) -> None:
    report = analyze(load_example("independent-operations"), registry)
    assert report.verdict == "consistent"
    assert report.exploration.explored == 120
    assert report.counterexample is None


# -- counterexamples -------------------------------------------------------------------------


@pytest.mark.parametrize("name", [*UNSAFE, "release-pipeline"])
def test_counterexamples_replay_and_differ_by_one_swap(registry: ToolRegistry, name: str) -> None:
    workflow = load_example(name)
    ce = analyze(
        workflow, registry, ExploreOptions(max_schedules=200), suggest=False
    ).counterexample
    assert ce is not None
    a, b = ce.a.schedule, ce.b.schedule
    i = next(k for k in range(len(a)) if a[k] != b[k])
    assert (a[i], a[i + 1]) == (b[i + 1], b[i]) == ce.racing_actions
    assert a[:i] == b[:i]
    assert a[i + 2 :] == b[i + 2 :]
    left = run_schedule(workflow, registry, tuple(a))
    right = run_schedule(workflow, registry, tuple(b))
    assert left.state == ce.a.final_state
    assert right.state == ce.b.final_state
    assert differences(left, right, workflow.comparison) == ce.differences
    assert ce.differences


def test_divergence_blames_the_stale_read_not_the_schedule_position(
    registry: ToolRegistry,
) -> None:
    ce = analyze(load_example("access-revoke-share"), registry).counterexample
    assert ce is not None
    assert ce.first_divergence is not None
    assert ce.first_divergence.difference.action == "share_document"
    assert "/employees/jordan/active as true in A and false in B" in (
        ce.first_divergence.explanation
    )


def test_last_writer_wins_diverges_in_state(registry: ToolRegistry) -> None:
    workflow = make_workflow(set_action("a", "/x", 1), set_action("b", "/x", 2))
    ce = analyze(workflow, registry).counterexample
    assert ce is not None
    assert ce.first_divergence is not None
    assert ce.first_divergence.after_steps == 2
    assert ce.first_divergence.difference.aspect == "state"
    assert ce.first_divergence.explanation == (
        "After the same actions, state /x is 2 in A but 1 in B."
    )


def test_identical_schedules_have_no_divergence(registry: ToolRegistry) -> None:
    workflow = load_example("invoice-update-send")
    run = run_schedule(workflow, registry, ("send_invoice", "update_invoice", "count_invoice"))
    assert first_divergence(run, run, workflow.comparison) is None
    assert differences(run, run, workflow.comparison) == []


def test_diff_reports_the_smallest_differing_subtree() -> None:
    a = {"same": 1, "deep": {"x": [1, 2]}, "gone": 0}
    b = {"same": 1, "deep": {"x": [1, 3]}, "new": 0}
    assert [p for p, _, _ in diff_values(a, b)] == ["/deep/x/1", "/gone", "/new"]


# -- comparison policy -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("streams", "order", "verdict"),
    [
        (("ada", "bob"), "stream", "consistent"),
        (("ada", "bob"), "global", "order_dependent"),
        (("ada", "ada"), "stream", "order_dependent"),
        (("ada", "ada"), "unordered", "consistent"),
    ],
)
def test_effect_order_policy(
    registry: ToolRegistry, streams: tuple[str, str], order: str, verdict: str
) -> None:
    workflow = make_workflow(
        emit_action("a", "email", "one", stream=streams[0]),
        emit_action("b", "email", "two", stream=streams[1]),
        comparison={"effect_order": order},
    )
    report = analyze(workflow, registry)
    assert report.verdict == verdict
    assert report.comparison.effect_order == order


def test_ignored_state_is_excluded_and_disclosed(registry: ToolRegistry) -> None:
    actions = [set_action("a", "/log", 1), set_action("b", "/log", 2)]
    policy = {"ignore_state": ["/log", "/not/there"]}
    report = analyze(make_workflow(*actions, comparison=policy), registry)
    assert report.verdict == "consistent"
    assert report.comparison.ignore_state == ("/log", "/not/there")
    # An assertion on ignored state still counts.
    checked = make_workflow(
        *actions, comparison=policy, assertions=[{"type": "state", "path": "/log", "value": 2}]
    )
    assert analyze(checked, registry).verdict == "order_dependent"


# -- assertions ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("assertion", "passes"),
    [
        ({"type": "state", "path": "/n", "value": 5}, True),
        ({"type": "state", "path": "/n", "value": 5.5}, False),
        ({"type": "state", "path": "/n", "op": "gte", "value": 5}, True),
        ({"type": "state", "path": "/n", "op": "lte", "value": 4}, False),
        ({"type": "state", "path": "/s", "op": "gte", "value": 1}, False),
        ({"type": "state", "path": "/n", "op": "in", "value": [4, 5]}, True),
        ({"type": "state", "path": "/n", "op": "not_equals", "value": 5}, False),
        ({"type": "state", "path": "/ghost", "op": "not_equals", "value": 5}, False),
        ({"type": "state", "path": "/ghost", "op": "absent"}, True),
        ({"type": "state", "path": "/ghost", "value": None}, False),
        ({"type": "state", "path": "/null", "value": None}, True),
        ({"type": "state", "path": "/null", "op": "exists"}, True),
        ({"type": "state", "path": "/s", "op": "contains", "value": "ell"}, True),
        ({"type": "state", "path": "/l", "op": "contains", "value": [1]}, True),
        ({"type": "state", "path": "", "op": "contains", "value": "n"}, True),
        ({"type": "state", "path": "/n", "op": "contains", "value": 5}, False),
        ({"type": "result", "action": "e", "path": "/emitted", "value": True}, True),
        ({"type": "result", "action": "bad", "op": "exists"}, False),
        ({"type": "status", "action": "bad", "equals": "failed"}, True),
        ({"type": "status", "action": "bad"}, False),
        ({"type": "effect", "channel": "mail"}, True),
        ({"type": "effect", "channel": "mail", "where": {"to": "bob"}}, False),
        ({"type": "effect", "channel": "mail", "min": 0, "max": 0}, False),
        ({"type": "effect", "channel": "sms", "min": 0, "max": 0}, True),
        ({"type": "permitted_effects", "allow": [{"channel": "mail"}]}, True),
        ({"type": "permitted_effects", "allow": []}, False),
    ],
)
def test_assertion_semantics(
    registry: ToolRegistry, assertion: dict[str, Any], passes: bool
) -> None:
    workflow = make_workflow(
        emit_action("e", "mail", {"to": "ada"}),
        {"id": "bad", "tool": "state.get", "args": {"path": "/ghost"}, "depends_on": ["e"]},
        initial_state={"n": 5, "s": "hello", "l": [[1]], "null": None},
        assertions=[assertion],
    )
    report = analyze(workflow, registry)
    assert report.verdict == ("consistent" if passes else "assertion_failure")
    assert report.assertions[0].description
    if not passes:
        assert report.assertions[0].failures[0].detail
        assert report.exit_code == 1
        assert not report.suggestions
        assert "adding a dependency cannot fix it" in report.suggestion_note


# -- bounded exploration ---------------------------------------------------------------------


def test_truncated_exploration_never_claims_consistency(registry: ToolRegistry) -> None:
    workflow = make_workflow(*(set_action(f"a{i}", f"/{i}", i) for i in range(6)))
    at_limit = analyze(workflow, registry, ExploreOptions(max_schedules=720))
    assert (at_limit.verdict, at_limit.exploration.exhaustive) == ("consistent", True)
    below = analyze(workflow, registry, ExploreOptions(max_schedules=719))
    assert (below.verdict, below.exploration.exhaustive) == ("inconclusive", False)
    assert below.exploration.explored <= 719
    assert below.exploration.total_orders == 720
    assert below.exit_code == 3


@pytest.mark.parametrize(("limit", "exhaustive"), [(719, False), (720, True)])
def test_exhaustiveness_is_correct_when_the_total_is_too_costly_to_count(
    registry: ToolRegistry, limit: int, exhaustive: bool
) -> None:
    workflow = make_workflow(*(set_action(f"a{i}", f"/{i}", i) for i in range(6)))
    stats = analyze(
        workflow, registry, ExploreOptions(max_schedules=limit, count_budget=10)
    ).exploration
    assert stats.exhaustive is exhaustive
    assert stats.total_orders == (720 if exhaustive else None)
    assert stats.sampling == ("enumeration" if exhaustive else "ready-choice")


def test_bounded_runs_are_reproducible_and_seeded(registry: ToolRegistry) -> None:
    workflow = load_example("release-pipeline")
    options = ExploreOptions(max_schedules=300, seed=1)
    first = analyze(workflow, registry, options).model_dump_json()
    assert first == analyze(workflow, builtin_registry(), options).model_dump_json()
    other = analyze(workflow, registry, ExploreOptions(max_schedules=300, seed=2))
    assert other.model_dump_json() != first


def test_pair_probing_finds_a_needle_that_random_sampling_would_miss(
    registry: ToolRegistry,
) -> None:
    """30 actions, one race. The probes alone cover it, whatever the seed."""
    actions = [set_action(f"a{i}", f"/{i}", i) for i in range(28)]
    actions += [set_action("x", "/shared", 1), set_action("y", "/shared", 2)]
    report = analyze(
        make_workflow(*actions), registry, ExploreOptions(max_schedules=900), suggest=False
    )
    assert report.verdict == "order_dependent"
    assert report.exploration.total_orders is None
    assert report.exploration.pairs_seen_both_ways == report.exploration.unordered_pairs == 435
    assert report.counterexample is not None
    assert set(report.counterexample.racing_actions) == {"x", "y"}


def test_unverified_fixes_are_labelled_and_become_verified_with_a_higher_limit(
    registry: ToolRegistry,
) -> None:
    padding = [set_action(f"p{i}", f"/{i}", i) for i in range(4)]
    workflow = make_workflow(
        set_action("x", "/s", 1),
        set_action("y", "/s", 2),
        *padding,
        assertions=[{"type": "state", "path": "/s", "value": 2}],
    )
    low = analyze(workflow, registry, ExploreOptions(max_schedules=100))
    assert [s.status for s in low.suggestions] == ["unverified", "rejected"]
    assert "bounded" in low.suggestions[0].reason
    high = analyze(workflow, registry, ExploreOptions(max_schedules=1000))
    assert [s.status for s in high.suggestions] == ["verified", "rejected"]
    assert high.suggestions[0].exploration.explored == 360


# -- repair ----------------------------------------------------------------------------------


def test_without_assertions_both_directions_are_offered_with_a_warning(
    registry: ToolRegistry,
) -> None:
    workflow = make_workflow(set_action("x", "/s", 1), set_action("y", "/s", 2))
    report = analyze(workflow, registry)
    assert [s.status for s in report.suggestions] == ["verified", "verified"]
    assert not any(s.checked_against_assertions for s in report.suggestions)
    assert "check that this direction" in report.suggestions[0].reason


def test_repair_chains_several_races(registry: ToolRegistry) -> None:
    workflow = make_workflow(
        set_action("x", "/s", 1),
        set_action("y", "/s", 2),
        set_action("z", "/s", 3),
        assertions=[{"type": "state", "path": "/s", "value": 3}],
    )
    best = analyze(workflow, registry).suggestions[0]
    assert best.status == "verified"
    edges = tuple((d.before, d.after) for d in best.add_dependencies)
    assert analyze(workflow.with_dependencies(edges), registry).verdict == "consistent"


def test_unfixable_workflows_say_so(registry: ToolRegistry) -> None:
    workflow = make_workflow(
        set_action("x", "/s", 1),
        set_action("y", "/s", 2),
        assertions=[{"type": "state", "path": "/s", "value": 99}],
    )
    report = analyze(workflow, registry)
    assert {s.status for s in report.suggestions} == {"rejected"}
    assert "may not fix" in report.suggestion_note


def test_repair_search_is_bounded(registry: ToolRegistry) -> None:
    actions = [
        {"id": f"a{i}", "tool": "state.append", "args": {"path": "/l", "value": i}}
        for i in range(6)
    ]
    impossible = [{"type": "state", "path": "/l", "value": "never"}]
    report = analyze(make_workflow(*actions, assertions=impossible), registry)
    assert report.distinct_outcomes == 720
    assert len(report.outcomes) == 20
    assert {s.status for s in report.suggestions} <= {"rejected"}
    assert "Stopped after 32" in report.suggestion_note


# -- properties ------------------------------------------------------------------------------


@st.composite
def disjoint_workflows(draw: st.DrawFn) -> Any:
    """Actions that touch disjoint state and streams, with arbitrary dependencies."""
    size = draw(st.integers(1, 5))
    actions = []
    for i in range(size):
        deps = [f"a{j}" for j in range(i) if draw(st.booleans())]
        value = draw(st.integers() | st.text(max_size=5) | st.none())
        if draw(st.booleans()):
            actions.append(set_action(f"a{i}", f"/k{i}", value, *deps))
        else:
            actions.append(emit_action(f"a{i}", "out", value, *deps, stream=f"s{i}"))
    return make_workflow(*actions)


@given(disjoint_workflows())
def test_independent_operations_always_agree(workflow: Any) -> None:
    report = analyze(workflow, builtin_registry())
    assert report.verdict == "consistent"
    assert report.exploration.exhaustive
    assert report.distinct_outcomes == 1


@st.composite
def racy_workflows(draw: st.DrawFn) -> Any:
    """Small workflows whose actions share two keys and one effect stream."""
    actions = []
    for i in range(draw(st.integers(2, 5))):
        deps = [f"a{j}" for j in range(i) if draw(st.integers(0, 3)) == 0]
        path = draw(st.sampled_from(["/x", "/y"]))
        tool, args = draw(
            st.sampled_from(
                [
                    ("state.set", {"path": path, "value": i}),
                    ("state.get", {"path": path}),
                    ("state.increment", {"path": path, "by": i}),
                    ("effect.emit", {"channel": "out", "payload": i}),
                ]
            )
        )
        actions.append({"id": f"a{i}", "tool": tool, "args": args, "depends_on": deps})
    return make_workflow(*actions, initial_state={"x": 0, "y": 0})


@given(racy_workflows())
def test_reports_are_sound_on_random_workflows(workflow: Any) -> None:
    registry = builtin_registry()
    report = analyze(workflow, registry)

    # Recompute the outcome partition independently, from scratch, for every schedule.
    seen = []
    for schedule in Graph(workflow).schedules():
        run = run_schedule(workflow, registry, schedule)
        key = (
            run.state,
            {s.action: (s.status, s.result, s.error) for s in run.steps},
            [e.payload for e in run.effects],
        )
        if key not in seen:
            seen.append(key)
    assert report.distinct_outcomes == len(seen)
    assert (report.verdict == "consistent") == (len(seen) == 1)

    for suggestion in report.suggestions:
        assert suggestion.status == "verified"
        edges = tuple((d.before, d.after) for d in suggestion.add_dependencies)
        assert analyze(workflow.with_dependencies(edges), registry).verdict == "consistent"


def test_reports_round_trip_through_json(registry: ToolRegistry) -> None:
    report = analyze(load_example("inventory-update-report"), registry)
    assert Report.model_validate_json(report.model_dump_json()) == report
