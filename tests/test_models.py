from __future__ import annotations

import json
from typing import Any

import pytest

from conftest import make_workflow, set_action
from orderrift import WorkflowError, load_workflow, parse_workflow

ACTION = set_action("a", "/x", 1)


def problems(document: Any) -> str:
    with pytest.raises(WorkflowError) as caught:
        parse_workflow(document)
    return "\n".join(caught.value.problems)


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ("{not json", "invalid JSON"),
        ('{"name": "x", "name": "y", "actions": []}', "duplicate object key 'name'"),
        ('{"name": "x", "initial_state": {"a": NaN}, "actions": []}', "NaN is not valid JSON"),
        ("[]", "valid dictionary"),
        ("[" * 100_000, "invalid JSON"),
        ({"name": "x"}, "actions: Field required"),
        ({"name": "x", "actions": []}, "at least 1"),
        ({"name": "bad name!", "actions": [ACTION]}, "name:"),
        ({"name": "x", "actions": [{**ACTION, "depend_on": ["b"]}]}, "depend_on: Extra inputs"),
        ({"name": "x", "actions": [ACTION], "schema_version": "2"}, "schema_version"),
        ({"name": "x", "actions": [set_action(f"a{i}", "/x", 1) for i in range(201)]}, "at most"),
        (
            {"name": "x", "actions": [ACTION], "comparison": {"ignore_state": ["x"]}},
            "start with '/'",
        ),
    ],
)
def test_invalid_documents_are_rejected_with_a_location(document: Any, message: str) -> None:
    assert message in problems(document)


@pytest.mark.parametrize(
    ("assertion", "message"),
    [
        ({"type": "state", "path": "/x"}, "requires a value"),
        ({"type": "state", "path": "/x", "op": "exists", "value": 1}, "does not take a value"),
        ({"type": "state", "path": "/x", "op": "in", "value": 1}, "requires a list"),
        ({"type": "effect", "channel": "c", "min": 2, "max": 1}, "greater than or equal"),
        ({"type": "nonsense"}, "does not match any of the expected tags"),
        ({"type": "status", "action": "ghost"}, "unknown action 'ghost'"),
    ],
)
def test_invalid_assertions_are_rejected(assertion: dict[str, Any], message: str) -> None:
    assert message in problems({"name": "x", "actions": [ACTION], "assertions": [assertion]})


def test_null_is_an_explicit_value_for_comparisons() -> None:
    make_workflow(ACTION, assertions=[{"type": "state", "path": "/x", "value": None}])


def test_digest_tracks_content_not_formatting() -> None:
    document = {"name": "x", "actions": [ACTION]}
    compact, pretty = json.dumps(document), json.dumps(document, indent=4)
    assert parse_workflow(compact).digest == parse_workflow(pretty).digest
    document["initial_state"] = {"y": 1}
    assert parse_workflow(document).digest != parse_workflow(compact).digest


def test_with_dependencies_adds_without_mutating_or_duplicating() -> None:
    original = make_workflow(set_action("a", "/a", 1), set_action("b", "/b", 1, "a"))
    same = original.with_dependencies((("a", "b"),))
    assert same.actions[1].depends_on == ("a",)
    loose = make_workflow(set_action("a", "/a", 1), set_action("b", "/b", 1))
    assert loose.with_dependencies((("a", "b"),)).actions[1].depends_on == ("a",)
    assert loose.actions[1].depends_on == ()


def test_files_may_carry_a_byte_order_mark(tmp_path) -> None:
    file = tmp_path / "w.json"
    file.write_text(json.dumps({"name": "x", "actions": [ACTION]}), encoding="utf-8-sig")
    assert load_workflow(file).name == "x"
    with pytest.raises(WorkflowError, match="cannot read"):
        load_workflow(tmp_path / "missing.json")
