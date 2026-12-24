"""Evaluation of declarative assertions against a finished execution."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .engine import Execution
from .models import (
    Assertion,
    EffectAssertion,
    EffectPattern,
    PermittedEffectsAssertion,
    ResultAssertion,
    StateAssertion,
    StatusAssertion,
    Workflow,
)
from .state import MISSING, canonical_json, get_at, json_equal
from .tools import Effect


@dataclass(frozen=True)
class AssertionResult:
    passed: bool
    detail: str


def _show(value: Any) -> str:
    if value is MISSING:
        return "nothing"
    text = canonical_json(value)
    return text if len(text) <= 160 else text[:157] + "..."


def _compare(op: str, actual: Any, expected: Any) -> bool:
    if op == "exists":
        return actual is not MISSING
    if op == "absent":
        return actual is MISSING
    if actual is MISSING:
        return False
    if op == "equals":
        return json_equal(actual, expected)
    if op == "not_equals":
        return not json_equal(actual, expected)
    if op == "in":
        return any(json_equal(actual, item) for item in expected)
    if op == "contains":
        if isinstance(actual, str):
            return isinstance(expected, str) and expected in actual
        if isinstance(actual, list):
            return any(json_equal(item, expected) for item in actual)
        return isinstance(actual, dict) and isinstance(expected, str) and expected in actual
    numeric = all(
        isinstance(v, int | float) and not isinstance(v, bool) for v in (actual, expected)
    )
    if not numeric:
        return False
    return bool(actual >= expected) if op == "gte" else bool(actual <= expected)


def _matches(pattern: EffectPattern, effect: Effect) -> bool:
    if pattern.channel != effect.channel:
        return False
    payload = effect.payload if isinstance(effect.payload, dict) else {}
    return all(k in payload and json_equal(payload[k], v) for k, v in pattern.where.items())


def _pattern_text(pattern: EffectPattern) -> str:
    return pattern.channel + (f" where {_show(pattern.where)}" if pattern.where else "")


def describe(assertion: Assertion) -> str:
    """One-line human description, used when no message is given."""
    if isinstance(assertion, StateAssertion | ResultAssertion):
        subject = (
            f"state {assertion.path or '/'}"
            if isinstance(assertion, StateAssertion)
            else f"result of {assertion.action}{' at ' + assertion.path if assertion.path else ''}"
        )
        value = "" if assertion.op in ("exists", "absent") else f" {_show(assertion.value)}"
        return f"{subject} {assertion.op}{value}"
    if isinstance(assertion, StatusAssertion):
        return f"status of {assertion.action} is {assertion.equals}"
    if isinstance(assertion, EffectAssertion):
        bound = (
            f"at least {assertion.min}"
            if assertion.max is None
            else (
                f"exactly {assertion.min}"
                if assertion.max == assertion.min
                else f"{assertion.min} to {assertion.max}"
            )
        )
        return f"{bound} effect(s) on {_pattern_text(assertion)}"
    allowed = ", ".join(_pattern_text(p) for p in assertion.allow) or "none"
    return f"only permitted effects: {allowed}"


def evaluate(assertion: Assertion, execution: Execution) -> AssertionResult:
    if isinstance(assertion, StateAssertion):
        actual = _lookup(execution.state, assertion.path)
        return AssertionResult(
            _compare(assertion.op, actual, assertion.value), f"found {_show(actual)}"
        )
    if isinstance(assertion, ResultAssertion):
        step = execution.step(assertion.action)
        actual = _lookup(step.result, assertion.path) if step.status == "ok" else MISSING
        detail = f"found {_show(actual)}" if step.status == "ok" else f"action {step.status}"
        return AssertionResult(_compare(assertion.op, actual, assertion.value), detail)
    if isinstance(assertion, StatusAssertion):
        step = execution.step(assertion.action)
        detail = step.status + (f": {step.error}" if step.error else "")
        return AssertionResult(step.status == assertion.equals, detail)
    if isinstance(assertion, EffectAssertion):
        found = sum(_matches(assertion, e) for e in execution.effects)
        passed = found >= assertion.min and (assertion.max is None or found <= assertion.max)
        on_channel = [e.payload for e in execution.effects if e.channel == assertion.channel]
        return AssertionResult(
            passed, f"found {found} matching; {assertion.channel} effects: {_show(on_channel)}"
        )
    if isinstance(assertion, PermittedEffectsAssertion):
        rejected = [
            {"channel": e.channel, "action": e.action, "payload": e.payload}
            for e in execution.effects
            if not any(_matches(p, e) for p in assertion.allow)
        ]
        detail = f"not permitted: {_show(rejected)}" if rejected else "all effects permitted"
        return AssertionResult(not rejected, detail)
    raise NotImplementedError(type(assertion).__name__)


def _lookup(root: Any, pointer: str) -> Any:
    sentinel = object()
    value = get_at(root, pointer, default=sentinel)
    return MISSING if value is sentinel else value


def evaluate_all(workflow: Workflow, execution: Execution) -> tuple[AssertionResult, ...]:
    return tuple(evaluate(a, execution) for a in workflow.assertions)
