"""The analysis pipeline and its machine-readable report."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from ._version import __version__
from .assertions import describe
from .compare import Difference, Divergence, differences, first_divergence
from .engine import Execution
from .explore import Exploration, ExplorationStats, ExploreOptions, Explorer, racing_pair
from .models import ComparisonPolicy, Workflow
from .repair import Suggestion, suggest_dependencies
from .tools import Access, Effect, ToolRegistry

Verdict = Literal["consistent", "order_dependent", "assertion_failure", "inconclusive"]

VERDICT_TEXT: dict[Verdict, str] = {
    "consistent": "Every valid order was explored. All produced one outcome.",
    "order_dependent": "Valid orders of the same actions produced different outcomes.",
    "assertion_failure": "The outcome did not depend on order, but an assertion failed.",
    "inconclusive": (
        "No problem was found, but exploration was bounded. This is not a proof of consistency."
    ),
}


#: Reports list at most this many outcome classes and failure examples. Totals are always exact.
MAX_LISTED_OUTCOMES = 20
MAX_LISTED_FAILURES = 5


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True)


class AccessRecord(_Model):
    path: str
    exists: bool
    value: Any = None


class EffectRecord(_Model):
    channel: str
    stream: str
    payload: Any
    action: str


class StepRecord(_Model):
    action: str
    tool: str
    status: Literal["ok", "failed", "skipped"]
    result: Any
    error: str | None
    reads: list[AccessRecord]
    writes: list[AccessRecord]
    effects: list[EffectRecord]
    state_after: Any


class Trace(_Model):
    schedule: list[str]
    steps: list[StepRecord]
    final_state: Any
    effects: list[EffectRecord]


class WorkflowSummary(_Model):
    name: str
    title: str
    digest: str
    actions: int
    dependencies: int


class OutcomeSummary(_Model):
    id: str
    fingerprint: str
    schedules: int
    example_schedule: list[str]
    failed_assertions: list[int]


class AssertionFailure(_Model):
    outcome: str
    schedule: list[str]
    detail: str


class AssertionSummary(_Model):
    index: int
    type: str
    description: str
    passed_schedules: int
    failed_schedules: int
    failures: list[AssertionFailure] = Field(
        description="Examples from up to five failing outcomes."
    )


class Counterexample(_Model):
    """Two valid schedules that differ by one adjacent swap and disagree on the outcome."""

    racing_actions: tuple[str, str]
    first_divergence: Divergence | None
    differences: list[Difference]
    a: Trace
    b: Trace


class Report(_Model):
    report_version: Literal["1"] = "1"
    orderrift_version: str = __version__
    workflow: WorkflowSummary
    verdict: Verdict
    summary: str
    exploration: ExplorationStats
    comparison: ComparisonPolicy
    distinct_outcomes: int
    inconsistent_schedules: int = Field(
        description="Explored schedules whose outcome differs from the baseline schedule's."
    )
    outcomes: list[OutcomeSummary] = Field(description="The first 20 distinct outcomes found.")
    assertions: list[AssertionSummary]
    counterexample: Counterexample | None
    suggestions: list[Suggestion]
    suggestion_note: str

    @property
    def exit_code(self) -> int:
        return {"consistent": 0, "inconclusive": 3}.get(self.verdict, 1)


def _access(access: Access) -> AccessRecord:
    return AccessRecord(path=access.path, exists=access.exists, value=access.value)


def _effect(effect: Effect) -> EffectRecord:
    return EffectRecord(
        channel=effect.channel, stream=effect.stream, payload=effect.payload, action=effect.action
    )


def trace_of(execution: Execution) -> Trace:
    return Trace(
        schedule=list(execution.schedule),
        steps=[
            StepRecord(
                action=s.action,
                tool=s.tool,
                status=s.status,
                result=s.result,
                error=s.error,
                reads=[_access(r) for r in s.reads],
                writes=[_access(w) for w in s.writes],
                effects=[_effect(e) for e in s.effects],
                state_after=execution.states[i],
            )
            for i, s in enumerate(execution.steps, start=1)
        ],
        final_state=execution.state,
        effects=[_effect(e) for e in execution.effects],
    )


def counterexample_of(a: Execution, b: Execution, policy: ComparisonPolicy) -> Counterexample:
    return Counterexample(
        racing_actions=racing_pair(a.schedule, b.schedule),
        first_divergence=first_divergence(a, b, policy),
        differences=differences(a, b, policy),
        a=trace_of(a),
        b=trace_of(b),
    )


def _verdict(exploration: Exploration) -> Verdict:
    if exploration.order_dependent:
        return "order_dependent"
    if exploration.failed_assertions:
        return "assertion_failure"
    return "consistent" if exploration.stats.exhaustive else "inconclusive"


def _assertion_summaries(exploration: Exploration) -> list[AssertionSummary]:
    summaries = []
    for i, assertion in enumerate(exploration.workflow.assertions):
        failing = [o for o in exploration.outcomes if not o.assertions[i].passed]
        failed = sum(o.schedules for o in failing)
        summaries.append(
            AssertionSummary(
                index=i,
                type=assertion.type,
                description=assertion.message or describe(assertion),
                passed_schedules=exploration.stats.explored - failed,
                failed_schedules=failed,
                failures=[
                    AssertionFailure(
                        outcome=o.id,
                        schedule=list(o.example.schedule),
                        detail=o.assertions[i].detail,
                    )
                    for o in failing[:MAX_LISTED_FAILURES]
                ],
            )
        )
    return summaries


def analyze(
    workflow: Workflow,
    registry: ToolRegistry,
    options: ExploreOptions | None = None,
    *,
    suggest: bool = True,
) -> Report:
    """Explore a workflow, isolate a counterexample and look for missing dependencies.

    The report contains no timestamps or timings: equal inputs give byte-identical reports.
    """
    options = options or ExploreOptions()
    explorer = Explorer(workflow, registry, options)
    exploration = explorer.explore()
    verdict = _verdict(exploration)

    counterexample = None
    suggestions: list[Suggestion] = []
    note = ""
    pair = explorer.isolate_race(exploration)
    if pair:
        counterexample = counterexample_of(*pair, workflow.comparison)
        if suggest:
            repair = suggest_dependencies(
                workflow, registry, options, counterexample.racing_actions
            )
            suggestions, note = repair.suggestions, repair.note
        else:
            note = "Suggestions were not requested."
    elif verdict == "assertion_failure":
        note = "Every explored order had the same outcome, so adding a dependency cannot fix it."

    return Report(
        workflow=WorkflowSummary(
            name=workflow.name,
            title=workflow.title,
            digest=workflow.digest,
            actions=len(workflow.actions),
            dependencies=sum(len(a.depends_on) for a in workflow.actions),
        ),
        verdict=verdict,
        summary=VERDICT_TEXT[verdict],
        exploration=exploration.stats,
        comparison=workflow.comparison,
        distinct_outcomes=len(exploration.outcomes),
        inconsistent_schedules=exploration.stats.explored - exploration.baseline.schedules,
        outcomes=[
            OutcomeSummary(
                id=o.id,
                fingerprint=o.fingerprint,
                schedules=o.schedules,
                example_schedule=list(o.example.schedule),
                failed_assertions=[i for i, r in enumerate(o.assertions) if not r.passed],
            )
            for o in exploration.outcomes[:MAX_LISTED_OUTCOMES]
        ],
        assertions=_assertion_summaries(exploration),
        counterexample=counterexample,
        suggestions=suggestions,
        suggestion_note=note,
    )
