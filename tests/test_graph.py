from __future__ import annotations

import random
from collections import Counter
from itertools import pairwise, permutations
from math import factorial

import pytest
from hypothesis import given
from hypothesis import strategies as st

from conftest import make_workflow, set_action
from orderrift import Graph, ScheduleError, WorkflowError
from orderrift.graph import swap_path


@st.composite
def dags(draw: st.DrawFn, max_size: int = 6) -> Graph:
    """Random DAGs. Declaration order is shuffled so it is not already topological."""
    size = draw(st.integers(1, max_size))
    edges = {(i, j) for i in range(size) for j in range(i + 1, size) if draw(st.booleans())}
    declared = draw(st.permutations(range(size)))
    actions = [
        set_action(f"n{j}", f"/n{j}", j, *(f"n{i}" for i in range(size) if (i, j) in edges))
        for j in declared
    ]
    return Graph(make_workflow(*actions))


def respects_dependencies(graph: Graph, schedule: tuple[str, ...]) -> bool:
    position = {name: i for i, name in enumerate(schedule)}
    return all(
        position[graph.ids[p]] < position[name]
        for name in graph.ids
        for p in range(graph.size)
        if graph.predecessors[graph.index[name]] >> p & 1
    )


@given(dags())
def test_enumeration_matches_brute_force(graph: Graph) -> None:
    expected = {p for p in permutations(graph.ids) if respects_dependencies(graph, p)}
    found = list(graph.schedules())
    assert len(found) == len(set(found))
    assert set(found) == expected
    counts = graph.completion_counts()
    assert counts is not None
    assert counts[0] == len(expected)


@given(dags(max_size=10), st.integers())
def test_sampled_and_adjacent_schedules_are_valid(graph: Graph, seed: int) -> None:
    rng = random.Random(seed)
    for counts in (graph.completion_counts(), None):
        schedule = graph.sample(rng, counts)
        graph.check_schedule(schedule)
        assert respects_dependencies(graph, schedule)
    for a, b in graph.unordered_pairs():
        left, right = graph.adjacent_schedule(a, b), graph.adjacent_schedule(b, a)
        graph.check_schedule(left)
        graph.check_schedule(right)
        differing = [i for i in range(graph.size) if left[i] != right[i]]
        assert len(differing) == 2
        assert differing[1] == differing[0] + 1


@given(dags(max_size=8), st.integers())
def test_swap_path_moves_through_valid_schedules_one_swap_at_a_time(
    graph: Graph, seed: int
) -> None:
    rng = random.Random(seed)
    counts = graph.completion_counts()
    start, target = graph.sample(rng, counts), graph.sample(rng, counts)
    path = list(swap_path(start, target))
    assert path[0] == start
    assert path[-1] == target
    for schedule in path:
        graph.check_schedule(schedule)
    for x, y in pairwise(path):
        assert sum(p != q for p, q in zip(x, y, strict=True)) == 2


def test_uniform_sampling_is_uniform_on_a_lopsided_graph() -> None:
    # a -> b -> c alongside d: "d first" is 1 of 4 orders, but 1 of 2 ready choices.
    graph = Graph(
        make_workflow(
            set_action("a", "/a", 1),
            set_action("b", "/b", 1, "a"),
            set_action("c", "/c", 1, "b"),
            set_action("d", "/d", 1),
        )
    )
    rng = random.Random(7)
    counts = graph.completion_counts()
    drawn = Counter(graph.sample(rng, counts) for _ in range(4000))
    assert len(drawn) == 4
    assert all(850 < n < 1150 for n in drawn.values())
    biased = Counter(graph.sample(rng, None)[0] for _ in range(4000))
    assert biased["d"] > 1800


def test_independent_actions_have_factorial_orders() -> None:
    graph = Graph(make_workflow(*(set_action(f"a{i}", f"/{i}", i) for i in range(7))))
    counts = graph.completion_counts()
    assert counts is not None
    assert counts[0] == factorial(7)
    assert graph.completion_counts(budget=100) is None
    found, complete = graph.enumerate_up_to(factorial(7))
    assert complete
    assert len(found) == factorial(7)
    assert graph.enumerate_up_to(10)[1] is False


def problems_of(*actions, **extra) -> str:
    with pytest.raises(WorkflowError) as caught:
        make_workflow(*actions, **extra)
    return "\n".join(caught.value.problems)


def test_duplicate_ids_and_missing_dependencies_are_all_reported() -> None:
    text = problems_of(
        set_action("a", "/x", 1), set_action("a", "/y", 1), set_action("b", "/z", 1, "ghost")
    )
    assert "duplicate action id 'a'" in text
    assert "'b' depends on unknown action 'ghost'" in text
    assert "more than once" in problems_of(
        set_action("a", "/x", 1), set_action("b", "/y", 1, "a", "a")
    )


@pytest.mark.parametrize(
    ("actions", "cycle"),
    [
        ([set_action("a", "/x", 1, "a")], {"a"}),
        ([set_action("a", "/x", 1, "b"), set_action("b", "/x", 1, "a")], {"a", "b"}),
        (
            [
                set_action("entry", "/x", 1, "a"),
                set_action("a", "/x", 1, "b"),
                set_action("b", "/x", 1, "c"),
                set_action("c", "/x", 1, "a"),
            ],
            {"a", "b", "c"},
        ),
    ],
)
def test_cycles_are_reported_as_a_path(actions: list[dict], cycle: set[str]) -> None:
    text = problems_of(*actions)
    path = text.removeprefix("dependency cycle: ").split(" (")[0].split(" -> ")
    assert path[0] == path[-1]
    assert set(path) == cycle


def test_long_chains_do_not_overflow_the_stack() -> None:
    chain = [set_action("a0", "/x", 0)]
    chain += [set_action(f"a{i}", "/x", i, f"a{i - 1}") for i in range(1, 200)]
    graph = Graph(make_workflow(*reversed(chain)))
    assert list(graph.schedules()) == [tuple(f"a{i}" for i in range(200))]


def test_result_references_must_be_declared_dependencies() -> None:
    use = {"id": "use", "tool": "state.set", "args": {"path": "/x", "value": {"$result": "a"}}}
    assert "without depending on it" in problems_of(set_action("a", "/a", 1), use)
    use["args"] = {"path": "/x", "value": [{"$result": "ghost"}]}
    assert "unknown action 'ghost'" in problems_of(set_action("a", "/a", 1), use)


@pytest.mark.parametrize(
    ("schedule", "message"),
    [
        (("b", "a"), "before its dependencies: a"),
        (("a",), "missing actions: b"),
        (("a", "a"), "more than once"),
        (("a", "z"), "unknown actions: z"),
    ],
)
def test_invalid_schedules_are_rejected(schedule: tuple[str, ...], message: str) -> None:
    graph = Graph(make_workflow(set_action("a", "/x", 1), set_action("b", "/x", 2, "a")))
    with pytest.raises(ScheduleError, match=message):
        graph.check_schedule(schedule)
