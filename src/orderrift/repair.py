"""Search for missing dependencies and check them by exploring the revised workflow."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from .explore import Exploration, ExplorationStats, ExploreOptions, Explorer, racing_pair
from .graph import Graph
from .models import Workflow
from .tools import ToolRegistry

Edge = tuple[str, str]

SuggestionStatus = Literal["verified", "unverified", "rejected"]


class SuggestedDependency(BaseModel):
    model_config = ConfigDict(frozen=True)

    before: str
    after: str


class Suggestion(BaseModel):
    """A set of dependencies to add, with the evidence gathered for it.

    * ``verified``: every order of the revised workflow was explored, all produced one outcome
      and all assertions passed.
    * ``unverified``: no problem was found, but exploration of the revision was bounded.
    * ``rejected``: the revision gives one outcome, but that outcome fails an assertion.
    """

    model_config = ConfigDict(frozen=True)

    status: SuggestionStatus
    add_dependencies: list[SuggestedDependency]
    reason: str
    checked_against_assertions: bool
    exploration: ExplorationStats
    failed_assertions: list[int]


@dataclass
class RepairResult:
    suggestions: list[Suggestion]
    note: str


def _without_implied(workflow: Workflow, edges: frozenset[Edge]) -> tuple[Edge, ...]:
    """Drop edges already implied by the others. This never changes the set of valid orders."""
    kept = sorted(edges)
    for edge in sorted(edges):
        rest = tuple(e for e in kept if e != edge)
        if Graph(workflow.with_dependencies(rest)).precedes(*edge):
            kept = list(rest)
    return tuple(kept)


def _classify(workflow: Workflow, edges: tuple[Edge, ...], result: Exploration) -> Suggestion:
    stats = result.stats
    failed = result.failed_assertions
    status: SuggestionStatus
    if failed:
        status = "rejected"
        reason = "Every explored order gave one outcome, but that outcome fails an assertion."
    elif stats.exhaustive:
        status = "verified"
        reason = f"Every remaining order was explored ({stats.explored:,}) with one outcome."
        if workflow.assertions:
            reason += " All assertions passed."
        else:
            reason += " There are no assertions, so check that this direction is the one you want."
    else:
        status = "unverified"
        reason = (
            f"No divergence in {stats.explored:,} explored orders, but exploration was bounded. "
            "Raise the schedule limit to verify."
        )
    return Suggestion(
        status=status,
        add_dependencies=[SuggestedDependency(before=a, after=b) for a, b in edges],
        reason=reason,
        checked_against_assertions=bool(workflow.assertions),
        exploration=stats,
        failed_assertions=failed,
    )


def suggest_dependencies(
    workflow: Workflow,
    registry: ToolRegistry,
    options: ExploreOptions,
    race: Edge,
    *,
    max_candidates: int = 32,
) -> RepairResult:
    """Breadth-first search over added dependencies, starting from an isolated race.

    Each candidate workflow is fully re-explored. If it still diverges, its next race is isolated
    and both directions are tried. The search stops at the first depth that yields a usable fix,
    so suggestions add as few dependencies as this strategy can find.
    """
    x, y = race
    queue: deque[frozenset[Edge]] = deque([frozenset({(x, y)}), frozenset({(y, x)})])
    seen = set(queue)
    accepted: list[Suggestion] = []
    rejected: list[Suggestion] = []
    fix_depth: int | None = None
    tried = 0

    while queue:
        edges = queue.popleft()
        if fix_depth is not None and len(edges) > fix_depth:
            break
        if tried == max_candidates:
            break
        tried += 1
        candidate = workflow.with_dependencies(tuple(sorted(edges)))
        explorer = Explorer(candidate, registry, options)
        result = explorer.explore()
        pair = explorer.isolate_race(result)
        if pair:
            a, b = racing_pair(pair[0].schedule, pair[1].schedule)
            for edge in ((a, b), (b, a)):
                extended = edges | {edge}
                if extended not in seen:
                    seen.add(extended)
                    queue.append(extended)
            continue
        suggestion = _classify(workflow, _without_implied(workflow, edges), result)
        if suggestion.status == "rejected":
            rejected.append(suggestion)
        else:
            accepted.append(suggestion)
            fix_depth = len(edges)

    def rank(s: Suggestion) -> tuple[bool, int, int]:
        remaining = s.exploration.total_orders or s.exploration.explored
        return s.status != "verified", len(s.add_dependencies), -remaining

    accepted.sort(key=rank)
    rejected.sort(key=rank)
    if accepted:
        note = f"Explored {tried} candidate revision(s)."
    elif queue:
        note = f"Stopped after {tried} candidate revisions without finding a fix."
    else:
        note = (
            f"Tried {tried} candidate revision(s). None satisfied the assertions, so adding "
            "dependencies alone may not fix this workflow."
        )
    return RepairResult(accepted + rejected, note)
