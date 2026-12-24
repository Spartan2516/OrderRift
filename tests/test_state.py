from __future__ import annotations

import copy

import pytest
from hypothesis import given
from hypothesis import strategies as st

from orderrift.errors import PathError
from orderrift.state import (
    canonical_json,
    delete_at,
    format_pointer,
    get_at,
    json_equal,
    parse_pointer,
    set_at,
)

keys = st.text(max_size=6)


@given(st.lists(keys, max_size=5).map(tuple))
def test_pointer_round_trip(parts: tuple[str, ...]) -> None:
    assert parse_pointer(format_pointer(parts)) == parts


@given(st.lists(keys, min_size=1, max_size=4).map(tuple), st.integers())
def test_set_then_get_leaves_the_original_untouched(parts: tuple[str, ...], value: int) -> None:
    original = {"keep": {"nested": [1, 2]}}
    snapshot = copy.deepcopy(original)
    pointer = format_pointer(parts)
    updated = set_at(original, pointer, value)
    assert get_at(updated, pointer) == value
    assert original == snapshot


def test_lists_support_index_replace_append_and_delete() -> None:
    state = {"items": ["a", "b"]}
    assert set_at(state, "/items/1", "z") == {"items": ["a", "z"]}
    assert set_at(state, "/items/-", "c") == {"items": ["a", "b", "c"]}
    assert delete_at(state, "/items/0") == {"items": ["b"]}
    assert delete_at({"items": [{"x": 1, "y": 2}]}, "/items/0/x") == {"items": [{"y": 2}]}
    assert state == {"items": ["a", "b"]}


@pytest.mark.parametrize("pointer", ["/items/2", "/items/01", "/items/+1", "/items/x", "/nope/a"])
def test_missing_paths_raise(pointer: str) -> None:
    with pytest.raises(PathError):
        get_at({"items": ["a", "b"]}, pointer)


@pytest.mark.parametrize(
    ("operation", "message"),
    [
        (lambda: parse_pointer("no-slash"), "start with"),
        (lambda: set_at({"a": 1}, "/a/b", 1), "cannot descend"),
        (lambda: set_at({"a": []}, "/a/5", 1), "not an index"),
        (lambda: delete_at({}, ""), "root"),
        (lambda: delete_at({}, "/a"), "does not exist"),
    ],
)
def test_invalid_operations_explain_themselves(operation, message: str) -> None:
    with pytest.raises(PathError, match=message):
        operation()


def test_json_equality_is_strict_about_types() -> None:
    assert json_equal({"a": 1, "b": 2}, {"b": 2, "a": 1})
    assert not json_equal(1, True)
    assert not json_equal(0, False)
    assert canonical_json({"b": 1, "a": "é"}) == '{"a":"é","b":1}'
