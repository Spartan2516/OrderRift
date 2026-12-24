"""Explore the valid schedules of a workflow and group them by outcome."""

from __future__ import annotations

import random
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .assertions import AssertionResult, evaluate_all
from .compare import comparable_outcome
from .engine import Execution, Simulator
from .graph import DEFAULT_COUNT_BUDGET, Graph, Schedule, swap_path
from .models import Workflow
from .state import digest
from .tools import ToolRegistry

Sampling = Literal["enumeration", "uniform", "ready-choice"]


class ExploreOptions(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    max_schedules: int = Field(default=10_000, ge=1)
    seed: int = 0
    count_budget: int = Field(default=DEFAULT_COUNT_BUDGET, ge=1)


class ExplorationStats(BaseModel):
    """How much was explored. ``exhaustive`` is True only if every valid order was executed."""

    model_config = ConfigDict(frozen=True)

    exhaustive: bool
    explored: int
    total_orders: int | None = Field(description="None when the exact total was not computed.")
    max_schedules: int
    seed: int
    sampling: Sampling
    unordered_pairs: int
    pairs_seen_both_ways: int


@dataclass
class OutcomeClass:
    """All explored schedules that produced one outcome."""

    id: str
    fingerprint: str
    example: Execution
    assertions: tuple[AssertionResult, ...]
    schedules: int = 1


@dataclass
class Exploration:
    workflow: Workflow
    stats: ExplorationStats
    outcomes: list[OutcomeClass]
    actions_executed: int

    @property
    def baseline(self) -> OutcomeClass:
        return self.outcomes[0]

    @property
    def order_dependent(self) -> bool:
        return len(self.outcomes) > 1

    @property
    def failed_assertions(self) -> list[int]:
        """Indexes of assertions that failed in at least one explored schedule."""
        return [
            i
            for i in range(len(self.workflow.assertions))
            if any(not o.assertions[i].passed for o in self.outcomes)
        ]


class _PairCoverage:
    """Tracks which unordered pairs have been observed in both relative orders."""

    def __init__(self, graph: Graph) -> None:
        self._graph = graph
        self._before = [0] * graph.size

    def add(self, schedule: Schedule) -> None:
        done = 0
        for name in schedule:
            i = self._graph.index[name]
            self._before[i] |= done
            done |= 1 << i

    def seen_both_ways(self, pairs: list[tuple[str, str]]) -> int:
        index = self._graph.index
        return sum(
            bool(self._before[index[a]] >> index[b] & 1 and self._before[index[b]] >> index[a] & 1)
            for a, b in pairs
        )


class Explorer:
    """Runs one workflow under many schedules."""

    def __init__(
        self, workflow: Workflow, registry: ToolRegistry, options: ExploreOptions | None = None
    ) -> None:
        self.workflow = workflow
        self.options = options or ExploreOptions()
        self.simulator = Simulator(workflow, registry)
        self.graph = self.simulator.graph

    def evaluate(self, schedule: Schedule) -> tuple[str, Execution, tuple[AssertionResult, ...]]:
        """Run a schedule and return its outcome fingerprint, trace and assertion results."""
        execution = self.simulator.execute(schedule)
        checks = evaluate_all(self.workflow, execution)
        outcome = comparable_outcome(execution, self.workflow.comparison)
        # Assertions may look at data the comparison policy ignores, so they count separately.
        outcome["assertions"] = [c.passed for c in checks]
        return digest(outcome), execution, checks

    def explore(self) -> Exploration:
        options = self.options
        counts = self.graph.completion_counts(options.count_budget)
        total = counts[0] if counts else None
        pairs = self.graph.unordered_pairs()

        schedules: Iterator[Schedule]
        sampling: Sampling = "enumeration"
        if total is not None and total <= options.max_schedules:
            schedules, exhaustive = self.graph.schedules(), True
        elif total is None:
            # Too wide to count. Enumerating one past the limit still settles exhaustiveness.
            found, exhaustive = self.graph.enumerate_up_to(options.max_schedules)
            if exhaustive:
                schedules, total = iter(found), len(found)
            else:
                schedules, sampling = self._sample(None, pairs), "ready-choice"
        else:
            schedules, exhaustive = self._sample(counts, pairs), False
            sampling = "uniform"

        classes: dict[str, OutcomeClass] = {}
        coverage = _PairCoverage(self.graph)
        explored = 0
        for schedule in schedules:
            explored += 1
            if not exhaustive:
                coverage.add(schedule)
            fingerprint, execution, checks = self.evaluate(schedule)
            known = classes.get(fingerprint)
            if known:
                known.schedules += 1
            else:
                name = f"O{len(classes) + 1}"
                classes[fingerprint] = OutcomeClass(name, fingerprint, execution, checks)

        if exhaustive and explored != total:  # guards the central claim of the tool
            raise AssertionError(f"explored {explored} schedules but counted {total}")
        stats = ExplorationStats(
            exhaustive=exhaustive,
            explored=explored,
            total_orders=total,
            max_schedules=options.max_schedules,
            seed=options.seed,
            sampling=sampling,
            unordered_pairs=len(pairs),
            pairs_seen_both_ways=len(pairs) if exhaustive else coverage.seen_both_ways(pairs),
        )
        return Exploration(
            self.workflow, stats, list(classes.values()), self.simulator.actions_executed
        )

    def _sample(
        self, counts: dict[int, int] | None, pairs: list[tuple[str, str]]
    ) -> Iterator[Schedule]:
        """Yield distinct schedules up to the limit.

        The baseline comes first, then each unordered pair back to back in both orders, then
        seeded random draws. The middle phase finds any race that shows up as early as its two
        actions can run, regardless of the seed.
        """
        limit = self.options.max_schedules
        seen: set[Schedule] = set()

        def candidates() -> Iterator[Schedule]:
            yield self.graph.first()
            for a, b in pairs:
                yield self.graph.adjacent_schedule(a, b)
                yield self.graph.adjacent_schedule(b, a)
            # Repeated draws are possible, so attempts are bounded rather than looping forever.
            rng = random.Random(self.options.seed)  # noqa: S311 - reproducibility, not security
            for _ in range(limit * 4):
                yield self.graph.sample(rng, counts)

        for schedule in candidates():
            if schedule not in seen:
                seen.add(schedule)
                yield schedule
                if len(seen) == limit:
                    return

    def isolate_race(self, exploration: Exploration) -> tuple[Execution, Execution] | None:
        """Shrink two disagreeing schedules to a pair that differs by one adjacent swap.

        Walking from one schedule to the other by adjacent swaps must cross from one outcome to
        another at some step, because the two ends disagree. That step isolates a single race.
        """
        if not exploration.order_dependent:
            return None
        start = exploration.baseline.example.schedule
        target = exploration.outcomes[1].example.schedule
        previous: tuple[str, Execution] | None = None
        for schedule in swap_path(start, target):
            fingerprint, execution, _ = self.evaluate(schedule)
            if previous and previous[0] != fingerprint:
                return previous[1], execution
            previous = fingerprint, execution
        raise AssertionError("schedules with different outcomes had no differing neighbors")


def racing_pair(a: Schedule, b: Schedule) -> tuple[str, str]:
    """The two actions swapped between adjacent schedules, in the order ``a`` runs them."""
    i = next(k for k, (x, y) in enumerate(zip(a, b, strict=True)) if x != y)
    return a[i], a[i + 1]
