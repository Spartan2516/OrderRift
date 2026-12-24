"""The workflow document: what a user writes in JSON.

Structural checks live here as Pydantic constraints. Graph checks (duplicates, missing
dependencies, cycles) live in :mod:`orderrift.graph`, because they need the whole document.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    ValidationError,
    model_validator,
)

from .errors import PathError, WorkflowError
from .state import canonical_json, digest, parse_pointer

MAX_ACTIONS = 200


def _check_pointer(value: str) -> str:
    try:
        parse_pointer(value)
    except PathError as exc:
        raise ValueError(str(exc)) from None
    return value


Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,127}$")]
Pointer = Annotated[str, AfterValidator(_check_pointer)]
Operator = Literal["equals", "not_equals", "in", "contains", "gte", "lte", "exists", "absent"]


class StrictModel(BaseModel):
    # Unknown keys are errors: a typo such as "depend_on" must not silently drop an ordering
    # constraint and change what gets verified.
    model_config = ConfigDict(extra="forbid", frozen=True)


class Action(StrictModel):
    """One atomic tool call."""

    id: Identifier
    tool: str = Field(min_length=1)
    args: dict[str, JsonValue] = Field(default_factory=dict)
    depends_on: tuple[Identifier, ...] = ()
    description: str = ""


class _Comparison(StrictModel):
    op: Operator = "equals"
    value: JsonValue = None

    @model_validator(mode="after")
    def _value_matches_operator(self) -> _Comparison:
        has_value = "value" in self.model_fields_set
        if self.op in ("exists", "absent"):
            if has_value:
                raise ValueError(f"operator {self.op!r} does not take a value")
        elif not has_value:
            raise ValueError(f"operator {self.op!r} requires a value")
        if self.op == "in" and not isinstance(self.value, list):
            raise ValueError("operator 'in' requires a list value")
        return self


class StateAssertion(_Comparison):
    """Checks a value in the final state."""

    type: Literal["state"]
    path: Pointer
    message: str = ""


class ResultAssertion(_Comparison):
    """Checks the value an action returned."""

    type: Literal["result"]
    action: Identifier
    path: Pointer = ""
    message: str = ""


class StatusAssertion(StrictModel):
    """Checks whether an action succeeded, failed or was skipped."""

    type: Literal["status"]
    action: Identifier
    equals: Literal["ok", "failed", "skipped"] = "ok"
    message: str = ""


class EffectPattern(StrictModel):
    """Matches effects by channel and, optionally, by a subset of payload fields."""

    channel: str = Field(min_length=1)
    where: dict[str, JsonValue] = Field(default_factory=dict)


class EffectAssertion(EffectPattern):
    """Bounds how many matching effects may be emitted."""

    type: Literal["effect"]
    min: int = Field(default=1, ge=0)
    max: int | None = Field(default=None, ge=0)
    message: str = ""

    @model_validator(mode="after")
    def _bounds(self) -> EffectAssertion:
        if self.max is not None and self.max < self.min:
            raise ValueError("max must be greater than or equal to min")
        return self


class PermittedEffectsAssertion(StrictModel):
    """Fails if any emitted effect matches none of the ``allow`` patterns."""

    type: Literal["permitted_effects"]
    allow: tuple[EffectPattern, ...]
    message: str = ""


Assertion = Annotated[
    StateAssertion
    | ResultAssertion
    | StatusAssertion
    | EffectAssertion
    | PermittedEffectsAssertion,
    Field(discriminator="type"),
]


class ComparisonPolicy(StrictModel):
    """What counts as "the same outcome". The defaults are the strictest useful setting."""

    effect_order: Literal["stream", "global", "unordered"] = Field(
        default="stream",
        description=(
            "stream: order matters within a (channel, stream) pair. "
            "global: order matters across all effects. unordered: compare as a multiset."
        ),
    )
    ignore_state: tuple[Pointer, ...] = Field(
        default=(), description="State paths excluded from comparison. Always echoed in reports."
    )


class Workflow(StrictModel):
    schema_version: Literal["1"] = "1"
    name: Identifier
    title: str = ""
    description: str = ""
    initial_state: dict[str, JsonValue] = Field(default_factory=dict)
    actions: tuple[Action, ...] = Field(min_length=1, max_length=MAX_ACTIONS)
    assertions: tuple[Assertion, ...] = ()
    comparison: ComparisonPolicy = ComparisonPolicy()

    @property
    def digest(self) -> str:
        """Content hash, so a report can be tied to the exact workflow it describes."""
        return digest(self.model_dump(mode="json"))

    def with_dependencies(self, edges: tuple[tuple[str, str], ...]) -> Workflow:
        """Return a copy with extra ``(before, after)`` dependencies."""
        extra: dict[str, list[str]] = {}
        for before, after in edges:
            extra.setdefault(after, []).append(before)
        actions = tuple(
            a.model_copy(
                update={"depends_on": tuple(dict.fromkeys((*a.depends_on, *extra.get(a.id, ()))))}
            )
            for a in self.actions
        )
        return self.model_copy(update={"actions": actions})


def _reject_constant(token: str) -> Any:
    raise ValueError(f"{token} is not valid JSON")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def parse_workflow(source: str | bytes | dict[str, Any]) -> Workflow:
    """Parse and validate a workflow document, including its dependency graph."""
    from .graph import validate_graph  # local import: graph depends on models

    if isinstance(source, dict):
        data: Any = source
    else:
        try:
            data = json.loads(
                source,
                parse_constant=_reject_constant,
                object_pairs_hook=_reject_duplicate_keys,
            )
        except (ValueError, RecursionError) as exc:
            raise WorkflowError([f"invalid JSON: {exc or 'nesting is too deep'}"]) from None
    try:
        workflow = Workflow.model_validate(data)
        canonical_json(workflow.model_dump(mode="json"))
    except ValidationError as exc:
        problems = []
        for error in exc.errors(include_url=False):
            where = ".".join(str(part) for part in error["loc"]) or "workflow"
            problems.append(f"{where}: {error['msg']}")
        raise WorkflowError(problems) from None
    except (ValueError, RecursionError) as exc:
        raise WorkflowError([f"workflow is not representable as JSON: {exc}"]) from None
    validate_graph(workflow)
    return workflow


def load_workflow(path: str | Path) -> Workflow:
    try:
        raw = Path(path).read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise WorkflowError([f"cannot read {path}: {exc}"]) from None
    return parse_workflow(raw)
