from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest
from hypothesis import settings

from orderrift import ToolRegistry, Workflow, builtin_registry, parse_workflow

# Shared CI machines are slow and noisy, so wall-clock deadlines would cause false failures.
settings.register_profile("default", deadline=None)
settings.load_profile("default")


@pytest.fixture
def registry() -> ToolRegistry:
    return builtin_registry()


def make_workflow(*actions: dict[str, Any], **extra: Any) -> Workflow:
    return parse_workflow({"name": "test", "actions": list(actions), **extra})


def set_action(id: str, path: str, value: Any, *deps: str) -> dict[str, Any]:
    return {
        "id": id,
        "tool": "state.set",
        "args": {"path": path, "value": value},
        "depends_on": list(deps),
    }


def emit_action(
    id: str, channel: str, payload: Any, *deps: str, stream: str = ""
) -> dict[str, Any]:
    return {
        "id": id,
        "tool": "effect.emit",
        "args": {"channel": channel, "payload": payload, "stream": stream},
        "depends_on": list(deps),
    }


WorkflowFactory = Callable[..., Workflow]
