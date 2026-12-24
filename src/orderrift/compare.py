"""Decide whether two executions had the same outcome and, if not, where they parted ways.

An outcome has three parts, and all of them count: final state, what each action returned, and
the simulated external effects. Two runs that leave identical state but send different emails are
different outcomes.
"""

from __future__ import annotations

from collections.abc import Iterator
from itertools import zip_longest
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from .engine import Execution, Step
from .errors import PathError
from .models import ComparisonPolicy
from .state import MISSING, canonical_json, delete_at, format_pointer, json_equal
from .tools import Effect

Aspect = Literal["state", "status", "result", "effect", "read"]


class Difference(BaseModel):
    """One observable value that differs between two executions."""

    model_config = ConfigDict(frozen=True)

    aspect: Aspect
    location: str
    action: str | None = None
    a: Any = None
    b: Any = None
    missing_in: Literal["a", "b"] | None = None


class Divergence(BaseModel):
    """The earliest point at which both runs did the same work but observed something different."""

    model_config = ConfigDict(frozen=True)

    after_steps: int
    difference: Difference
    explanation: str


def comparable_state(state: Any, policy: ComparisonPolicy) -> Any:
    for pointer in policy.ignore_state:
        try:
            state = delete_at(state, pointer)
        except PathError:
            continue
    return state


def comparable_effects(effects: tuple[Effect, ...], policy: ComparisonPolicy) -> Any:
    """Normalize effects so that only the ordering the policy cares about is retained."""
    if policy.effect_order == "global":
        return [[e.channel, e.stream, e.payload] for e in effects]
    streams: dict[str, list[Any]] = {}
    for effect in effects:
        key = f"{effect.channel}[{effect.stream}]" if effect.stream else effect.channel
        streams.setdefault(key, []).append(effect.payload)
    if policy.effect_order == "unordered":
        return {k: sorted(v, key=canonical_json) for k, v in streams.items()}
    return streams


def comparable_outcome(execution: Execution, policy: ComparisonPolicy) -> dict[str, Any]:
    """The part of an execution that must match for two runs to be considered equivalent."""
    return {
        "state": comparable_state(execution.state, policy),
        "steps": {s.action: [s.status, s.result, s.error] for s in execution.steps},
        "effects": comparable_effects(execution.effects, policy),
    }


def diff_values(a: Any, b: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[str, Any, Any]]:
    """Yield ``(pointer, a, b)`` for each smallest differing subtree."""
    if a is b:
        return
    if a is MISSING or b is MISSING:
        yield format_pointer(path), a, b
    elif json_equal(a, b):
        return
    elif isinstance(a, dict) and isinstance(b, dict):
        for key in sorted(a.keys() | b.keys()):
            if key in a and key in b:
                yield from diff_values(a[key], b[key], (*path, key))
            else:
                yield format_pointer((*path, key)), a.get(key, MISSING), b.get(key, MISSING)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            yield from diff_values(x, y, (*path, str(i)))
    else:
        yield format_pointer(path), a, b


def _differences(
    aspect: Aspect, a: Any, b: Any, prefix: str = "", action: str | None = None
) -> list[Difference]:
    return [
        Difference(
            aspect=aspect,
            location=(prefix + pointer) or "/",
            action=action,
            a=None if x is MISSING else x,
            b=None if y is MISSING else y,
            missing_in="a" if x is MISSING else "b" if y is MISSING else None,
        )
        for pointer, x, y in diff_values(a, b)
    ]


def _effect_differences(
    a: tuple[Effect, ...], b: tuple[Effect, ...], policy: ComparisonPolicy
) -> list[Difference]:
    left, right = comparable_effects(a, policy), comparable_effects(b, policy)
    if isinstance(left, list):
        return _differences("effect", left, right, "effects")
    found = []
    for stream in sorted(left.keys() | right.keys()):
        pairs = zip_longest(left.get(stream, []), right.get(stream, []), fillvalue=MISSING)
        for i, (x, y) in enumerate(pairs):
            found += _differences("effect", x, y, f"{stream}/{i}")
    return found


def _step_differences(a: Step, b: Step) -> list[Difference]:
    if a.status != b.status:
        return [
            Difference(
                aspect="status", location="status", action=a.action, a=_status(a), b=_status(b)
            )
        ]
    if a.error != b.error:
        return [
            Difference(aspect="status", location="error", action=a.action, a=a.error, b=b.error)
        ]
    return _differences("result", a.result, b.result, action=a.action)


def _status(step: Step) -> str:
    return f"{step.status}: {step.error}" if step.error else step.status


def differences(a: Execution, b: Execution, policy: ComparisonPolicy) -> list[Difference]:
    """Every difference in outcome between two executions of the same workflow."""
    found = _differences(
        "state", comparable_state(a.state, policy), comparable_state(b.state, policy)
    )
    for step in a.steps:
        found += _step_differences(step, b.step(step.action))
    return found + _effect_differences(a.effects, b.effects, policy)


def _read_difference(a: Step, b: Step) -> Difference | None:
    """The first input that the same action saw differently in the two runs."""
    for x, y in zip(a.reads, b.reads, strict=False):
        if x.path != y.path:
            return None
        found = _differences(
            "read",
            x.value if x.exists else MISSING,
            y.value if y.exists else MISSING,
            x.path,
            a.action,
        )
        if found:
            return found[0]
    return None


def _render(value: Any, missing: bool) -> str:
    if missing:
        return "nothing"
    text = canonical_json(value)
    return text if len(text) <= 80 else text[:77] + "..."


def _explain(diff: Difference, cause: Difference | None) -> str:
    left = _render(diff.a, diff.missing_in == "a")
    right = _render(diff.b, diff.missing_in == "b")
    if diff.aspect == "state":
        text = f"After the same actions, state {diff.location} is {left} in A but {right} in B"
    elif diff.aspect == "effect":
        who = f"{diff.action} emitted" if diff.action else "the effects differ:"
        text = f"{who} {diff.location} = {left} in A but {right} in B"
    elif diff.aspect == "status":
        text = f"{diff.action} ended as {left} in A but {right} in B"
    else:
        where = "" if diff.location == "/" else f" at {diff.location}"
        text = f"{diff.action} returned {left}{where} in A but {right} in B"
    if cause:
        seen_a = _render(cause.a, cause.missing_in == "a")
        seen_b = _render(cause.b, cause.missing_in == "b")
        text += f", because it read {cause.location} as {seen_a} in A and {seen_b} in B"
    return text + "."


def first_divergence(a: Execution, b: Execution, policy: ComparisonPolicy) -> Divergence | None:
    """Find the first *meaningful* divergence.

    Different positions in the schedule are expected and are not reported. The runs are walked in
    lockstep. An action is compared once both runs have executed it, and state and effect streams
    are compared whenever both runs have executed the same set of actions.
    """
    position = {name: i for i, name in enumerate(b.schedule)}
    done_a: set[str] = set()
    done_b: set[str] = set()
    for t, (name_a, name_b) in enumerate(zip(a.schedule, b.schedule, strict=True), start=1):
        done_a.add(name_a)
        done_b.add(name_b)
        ready = [n for n in dict.fromkeys((name_a, name_b)) if n in done_a and n in done_b]
        for name in sorted(ready, key=position.__getitem__):
            step_a, step_b = a.step(name), b.step(name)
            found = _step_differences(step_a, step_b)
            for diff in _effect_differences(step_a.effects, step_b.effects, policy):
                found.append(diff.model_copy(update={"action": name}))
            if found:
                cause = _read_difference(step_a, step_b)
                return Divergence(
                    after_steps=t, difference=found[0], explanation=_explain(found[0], cause)
                )
        if done_a == done_b:
            found = _differences(
                "state",
                comparable_state(a.states[t], policy),
                comparable_state(b.states[t], policy),
            )
            found += _effect_differences(
                tuple(e for s in a.steps[:t] for e in s.effects),
                tuple(e for s in b.steps[:t] for e in s.effects),
                policy,
            )
            if found:
                return Divergence(
                    after_steps=t, difference=found[0], explanation=_explain(found[0], None)
                )
    return None
