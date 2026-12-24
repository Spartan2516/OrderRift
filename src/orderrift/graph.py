"""The workflow as a directed acyclic graph.

Sets of actions are represented as integer bitmasks. Bit ``i`` is the i-th action in declaration
order, which also fixes the lexicographic order in which schedules are enumerated.
"""

from __future__ import annotations

import random
from collections.abc import Iterator
from itertools import islice
from typing import Any

from .errors import ScheduleError, WorkflowError
from .models import ResultAssertion, StatusAssertion, Workflow

Schedule = tuple[str, ...]

#: Upper bound on memoized subproblems when counting orders. Counting is exponential in the
#: width of the graph, so wide graphs report an unknown total instead of stalling.
DEFAULT_COUNT_BUDGET = 100_000


def result_references(value: Any) -> Iterator[str]:
    """Yield the action ids used by ``{"$result": id}`` references inside an argument value."""
    if isinstance(value, dict):
        if "$result" in value:
            yield str(value["$result"])
        else:
            for item in value.values():
                yield from result_references(item)
    elif isinstance(value, list):
        for item in value:
            yield from result_references(item)


def _find_cycle(dependencies: dict[str, list[str]]) -> list[str]:
    """Return one cycle as a closed path, following "depends on" edges. Empty if acyclic."""
    done: set[str] = set()
    for root in dependencies:
        if root in done:
            continue
        path = [root]
        on_path = {root}
        iterators = [iter(dependencies[root])]
        while path:
            for nxt in iterators[-1]:
                if nxt in on_path:
                    return [*path[path.index(nxt) :], nxt]
                if nxt not in done:
                    path.append(nxt)
                    on_path.add(nxt)
                    iterators.append(iter(dependencies[nxt]))
                    break
            else:
                finished = path.pop()
                on_path.discard(finished)
                done.add(finished)
                iterators.pop()
    return []


def validate_graph(workflow: Workflow) -> None:
    """Raise WorkflowError listing every graph problem in the workflow."""
    problems: list[str] = []
    ids: set[str] = set()
    for action in workflow.actions:
        if action.id in ids:
            problems.append(f"duplicate action id {action.id!r}")
        ids.add(action.id)

    for action in workflow.actions:
        for dep in action.depends_on:
            if dep not in ids:
                problems.append(f"action {action.id!r} depends on unknown action {dep!r}")
        if len(set(action.depends_on)) != len(action.depends_on):
            problems.append(f"action {action.id!r} lists the same dependency more than once")

    for assertion in workflow.assertions:
        if isinstance(assertion, ResultAssertion | StatusAssertion) and assertion.action not in ids:
            problems.append(f"assertion refers to unknown action {assertion.action!r}")

    if problems:
        raise WorkflowError(problems)

    cycle = _find_cycle({a.id: list(a.depends_on) for a in workflow.actions})
    if cycle:
        raise WorkflowError([f"dependency cycle: {' -> '.join(cycle)} (each depends on the next)"])

    graph = Graph(workflow)
    for action in workflow.actions:
        for ref in result_references(action.args):
            if ref not in ids:
                problems.append(f"action {action.id!r} uses the result of unknown action {ref!r}")
            elif not graph.precedes(ref, action.id):
                problems.append(
                    f"action {action.id!r} uses the result of {ref!r} without depending on it"
                )
    if problems:
        raise WorkflowError(problems)


class Graph:
    """Dependency graph of a workflow whose ids and dependencies have been checked."""

    def __init__(self, workflow: Workflow) -> None:
        self.ids: Schedule = tuple(a.id for a in workflow.actions)
        self.index = {name: i for i, name in enumerate(self.ids)}
        self.size = len(self.ids)
        self.full = (1 << self.size) - 1
        self.predecessors = [
            sum(1 << self.index[d] for d in set(a.depends_on)) for a in workflow.actions
        ]
        self.ancestors = self._transitive_closure()

    def _transitive_closure(self) -> list[int]:
        ancestors = [0] * self.size
        done = 0
        while done != self.full:
            for i in self._ready(done):
                mask = self.predecessors[i]
                ancestors[i] = mask
                for j in range(self.size):
                    if mask >> j & 1:
                        ancestors[i] |= ancestors[j]
                done |= 1 << i
        return ancestors

    def _ready(self, done: int) -> list[int]:
        return [
            i
            for i, required in enumerate(self.predecessors)
            if not done >> i & 1 and required & ~done == 0
        ]

    def precedes(self, before: str, after: str) -> bool:
        """True if ``before`` is a direct or transitive dependency of ``after``."""
        return bool(self.ancestors[self.index[after]] >> self.index[before] & 1)

    def unordered_pairs(self) -> list[tuple[str, str]]:
        """Pairs of actions with no dependency path either way, in declaration order."""
        return [
            (a, b)
            for i, a in enumerate(self.ids)
            for b in self.ids[i + 1 :]
            if not self.precedes(a, b) and not self.precedes(b, a)
        ]

    def check_schedule(self, schedule: Schedule) -> None:
        """Raise ScheduleError unless ``schedule`` is a topological order of every action."""
        unknown = [s for s in schedule if s not in self.index]
        if unknown:
            raise ScheduleError(f"schedule contains unknown actions: {', '.join(unknown)}")
        if len(set(schedule)) != len(schedule):
            raise ScheduleError("schedule runs an action more than once")
        if len(schedule) != self.size:
            missing = [i for i in self.ids if i not in set(schedule)]
            raise ScheduleError(f"schedule is missing actions: {', '.join(missing)}")
        done = 0
        for name in schedule:
            i = self.index[name]
            unmet = self.predecessors[i] & ~done
            if unmet:
                deps = ", ".join(self.ids[j] for j in range(self.size) if unmet >> j & 1)
                raise ScheduleError(f"{name!r} runs before its dependencies: {deps}")
            done |= 1 << i

    # -- enumeration -------------------------------------------------------------------------

    def schedules(self) -> Iterator[Schedule]:
        """Yield every valid order once, in lexicographic order of declaration position."""
        order: list[int] = []
        done = 0
        stack = [iter(self._ready(0))]
        while stack:
            nxt = next(stack[-1], None)
            if nxt is None:
                stack.pop()
                if order:
                    done &= ~(1 << order.pop())
                continue
            order.append(nxt)
            done |= 1 << nxt
            if done == self.full:
                yield tuple(self.ids[i] for i in order)
                done &= ~(1 << order.pop())
            else:
                stack.append(iter(self._ready(done)))

    def completion_counts(self, budget: int = DEFAULT_COUNT_BUDGET) -> dict[int, int] | None:
        """Map each reachable set of finished actions to the number of ways to finish the rest.

        ``counts[0]`` is the exact number of valid schedules. Returns None if more than
        ``budget`` distinct sets are reachable.
        """
        layers: list[set[int]] = [{0}]
        reached = 1
        for _ in range(self.size):
            layer = {done | 1 << i for done in layers[-1] for i in self._ready(done)}
            reached += len(layer)
            if reached > budget:
                return None
            layers.append(layer)
        counts = {self.full: 1}
        for layer in reversed(layers[:-1]):
            for done in layer:
                counts[done] = sum(counts[done | 1 << i] for i in self._ready(done))
        return counts

    def sample(self, rng: random.Random, counts: dict[int, int] | None) -> Schedule:
        """Draw one schedule.

        With ``counts`` every valid schedule is equally likely. Without it, each step picks
        uniformly among ready actions, which favors some schedules over others.
        """
        done = 0
        order: list[str] = []
        while done != self.full:
            ready = self._ready(done)
            if counts is None:
                choice = ready[rng.randrange(len(ready))]
            else:
                ticket = rng.randrange(counts[done])
                for choice in ready:
                    ticket -= counts[done | 1 << choice]
                    if ticket < 0:
                        break
            order.append(self.ids[choice])
            done |= 1 << choice
        return tuple(order)

    def adjacent_schedule(self, first: str, second: str) -> Schedule:
        """A schedule that runs ``first`` then ``second`` back to back, as early as possible.

        Both must be unordered with respect to each other. Swapping the arguments changes only
        the order of the two actions, so the two results isolate that single race.
        """
        i, j = self.index[first], self.index[second]
        before = (self.ancestors[i] | self.ancestors[j]) & ~(1 << i | 1 << j)
        done = 0
        order: list[int] = []

        def run(targets: int) -> None:
            nonlocal done
            while targets & ~done:
                nxt = next(k for k in self._ready(done) if targets >> k & 1)
                order.append(nxt)
                done |= 1 << nxt

        run(before)
        order += [i, j]
        done |= 1 << i | 1 << j
        run(self.full)
        return tuple(self.ids[k] for k in order)

    def first(self) -> Schedule:
        """The baseline schedule: the lexicographically smallest valid order."""
        return next(iter(self.schedules()))

    def enumerate_up_to(self, limit: int) -> tuple[list[Schedule], bool]:
        """Return at most ``limit`` schedules and whether that was all of them."""
        found = list(islice(self.schedules(), limit + 1))
        return found[:limit], len(found) <= limit


def swap_path(start: Schedule, target: Schedule) -> Iterator[Schedule]:
    """Yield the schedules from ``start`` to ``target``, swapping one adjacent pair at a time.

    Every intermediate order is valid when both ends are valid orders of the same graph. Only
    pairs that the two ends order differently are swapped, and no dependency path can connect
    such a pair.
    """
    rank = {name: i for i, name in enumerate(target)}
    current = list(start)
    yield tuple(current)
    swapped = True
    while swapped:
        swapped = False
        for i in range(len(current) - 1):
            if rank[current[i]] > rank[current[i + 1]]:
                current[i], current[i + 1] = current[i + 1], current[i]
                swapped = True
                yield tuple(current)
