"""Deterministic execution of one schedule.

Actions are atomic: a tool runs to completion against the current state, and either all of its
writes and effects are applied or, on ToolError, none are. There is no wall clock, randomness or
I/O in the engine, so a schedule always produces the same trace as long as its tools are pure.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from .errors import PathError, ToolCrashError, ToolError, WorkflowError
from .graph import Graph, Schedule, result_references
from .models import Action, Workflow
from .state import get_at
from .tools import Access, Effect, Tool, ToolContext, ToolRegistry, check_json_value

Status = Literal["ok", "failed", "skipped"]


@dataclass(frozen=True)
class Step:
    """What one action observed and did."""

    action: str
    tool: str
    status: Status
    result: Any
    error: str | None
    reads: tuple[Access, ...]
    writes: tuple[Access, ...]
    effects: tuple[Effect, ...]


@dataclass(frozen=True)
class Checkpoint:
    """The world after some prefix of a schedule. Cheap to keep: state roots share structure."""

    state: Any
    effects: tuple[Effect, ...] = ()
    steps: tuple[Step, ...] = ()


@dataclass(frozen=True)
class Execution:
    """A complete run. ``states[i]`` is the state after ``i`` steps."""

    schedule: Schedule
    steps: tuple[Step, ...]
    state: Any
    effects: tuple[Effect, ...]
    states: tuple[Any, ...] = field(repr=False)

    def step(self, action: str) -> Step:
        return next(s for s in self.steps if s.action == action)


def _resolve(value: Any, results: dict[str, Any]) -> Any:
    """Replace ``{"$result": id, "path": pointer}`` references with earlier return values."""
    if isinstance(value, dict):
        if "$result" in value:
            return copy.deepcopy(get_at(results[value["$result"]], value.get("path", "")))
        return {k: _resolve(v, results) for k, v in value.items()}
    if isinstance(value, list):
        return [_resolve(v, results) for v in value]
    return value


def _reference_problems(value: Any) -> list[str]:
    if isinstance(value, dict):
        if "$result" in value:
            valid = (
                isinstance(value["$result"], str)
                and isinstance(value.get("path", ""), str)
                and set(value) <= {"$result", "path"}
            )
            return [] if valid else ['a reference must be {"$result": "<action>", "path": "/..."}']
        return [p for v in value.values() for p in _reference_problems(v)]
    if isinstance(value, list):
        return [p for v in value for p in _reference_problems(v)]
    return []


def _validation_summary(exc: ValidationError) -> str:
    return "; ".join(
        f"{'.'.join(map(str, e['loc'])) or 'args'}: {e['msg']}"
        for e in exc.errors(include_url=False)
    )


class Simulator:
    """Runs schedules of one workflow against isolated copies of its initial state."""

    def __init__(self, workflow: Workflow, registry: ToolRegistry) -> None:
        self.workflow = workflow
        self.graph = Graph(workflow)
        self._actions = {a.id: a for a in workflow.actions}
        self._tools: dict[str, Tool] = {}
        self._static_args: dict[str, BaseModel] = {}
        self._bind(registry)
        self._initial = Checkpoint(copy.deepcopy(workflow.initial_state))
        # Checkpoints for each prefix of the most recent schedule; see execute().
        self._trail: list[Checkpoint] = [self._initial]
        self.actions_executed = 0

    def _bind(self, registry: ToolRegistry) -> None:
        """Resolve tools and validate literal arguments before anything runs."""
        problems = []
        for action in self.workflow.actions:
            tool = registry.get(action.tool)
            if tool is None:
                known = ", ".join(registry.names())
                problems.append(
                    f"action {action.id!r} uses unknown tool {action.tool!r} (available: {known})"
                )
                continue
            self._tools[action.id] = tool
            bad_refs = _reference_problems(action.args)
            problems += [f"action {action.id!r}: {p}" for p in bad_refs]
            if not bad_refs and not any(result_references(action.args)):
                try:
                    self._static_args[action.id] = tool.args.model_validate(action.args)
                except ValidationError as exc:
                    problems.append(f"action {action.id!r}: {_validation_summary(exc)}")
        if problems:
            raise WorkflowError(problems)

    def execute(self, schedule: Schedule) -> Execution:
        """Run ``schedule`` and return its full trace.

        Work is reused from the previous call: execution resumes at the checkpoint where the two
        schedules first differ. Checkpoints are immutable, so this never changes the outcome.
        """
        self.graph.check_schedule(schedule)
        previous = self._trail[-1].steps
        shared = 0
        while shared < len(previous) and previous[shared].action == schedule[shared]:
            shared += 1
        del self._trail[shared + 1 :]
        for name in schedule[shared:]:
            self._trail.append(self._advance(self._trail[-1], self._actions[name]))
        end = self._trail[-1]
        return Execution(
            schedule=schedule,
            steps=end.steps,
            state=end.state,
            effects=end.effects,
            states=tuple(c.state for c in self._trail),
        )

    def _advance(self, world: Checkpoint, action: Action) -> Checkpoint:
        self.actions_executed += 1
        tool = self._tools[action.id]
        finished = {s.action: s for s in world.steps}
        blocked = [d for d in action.depends_on if finished[d].status != "ok"]
        if blocked:
            reason = f"skipped because {', '.join(blocked)} did not succeed"
            step = Step(action.id, tool.name, "skipped", None, reason, (), (), ())
            return Checkpoint(world.state, world.effects, (*world.steps, step))

        ctx = ToolContext(action.id, world.state)
        try:
            args = self._arguments(action, tool, finished)
            result = check_json_value(tool.handler(ctx, args))
            for access in ctx.writes:
                check_json_value(access.value)
            for effect in ctx.effects:
                check_json_value(effect.payload)
        except ToolError as exc:
            # Atomicity: keep what it read for diagnosis, drop its writes and effects.
            step = Step(action.id, tool.name, "failed", None, str(exc), tuple(ctx.reads), (), ())
            return Checkpoint(world.state, world.effects, (*world.steps, step))
        except Exception as exc:
            raise ToolCrashError(
                f"tool {tool.name!r} crashed in action {action.id!r}: {type(exc).__name__}: {exc}"
            ) from exc
        step = Step(
            action.id,
            tool.name,
            "ok",
            result,
            None,
            tuple(ctx.reads),
            tuple(ctx.writes),
            tuple(ctx.effects),
        )
        return Checkpoint(ctx.state, (*world.effects, *ctx.effects), (*world.steps, step))

    def _arguments(self, action: Action, tool: Tool, finished: dict[str, Step]) -> BaseModel:
        static = self._static_args.get(action.id)
        if static is not None:
            return static.model_copy(deep=True)
        results = {name: s.result for name, s in finished.items()}
        try:
            return tool.args.model_validate(_resolve(action.args, results))
        except PathError as exc:
            raise ToolError(f"cannot resolve arguments: {exc}") from exc
        except ValidationError as exc:
            raise ToolError(f"invalid arguments: {_validation_summary(exc)}") from exc


def run_schedule(workflow: Workflow, registry: ToolRegistry, schedule: Schedule) -> Execution:
    """Run a single schedule from scratch."""
    return Simulator(workflow, registry).execute(schedule)
