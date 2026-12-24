"""Tool registration and the context through which tools touch the simulated world."""

from __future__ import annotations

import copy
import importlib.util
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from pydantic import BaseModel, ConfigDict

from .errors import OrderRiftError, PathError
from .state import MISSING, canonical_json, delete_at, get_at, parse_pointer, set_at


class ToolArgs(BaseModel):
    """Base class for tool argument models. Unknown arguments are rejected."""

    model_config = ConfigDict(extra="forbid", strict=True)


@dataclass(frozen=True)
class Effect:
    """A simulated external side effect. Nothing is ever sent anywhere."""

    channel: str
    stream: str
    payload: Any
    action: str


@dataclass(frozen=True)
class Access:
    """One recorded state access. ``value`` is None when ``exists`` is False."""

    path: str
    exists: bool
    value: Any = None


@dataclass
class ToolContext:
    """Everything a tool may use. Values passed in and out are copies, never shared references."""

    action_id: str
    state: Any
    reads: list[Access] = field(default_factory=list)
    writes: list[Access] = field(default_factory=list)
    effects: list[Effect] = field(default_factory=list)

    def read(self, path: str, default: Any = MISSING) -> Any:
        """Read a state value. Raises PathError if it is absent and no default is given."""
        try:
            value = copy.deepcopy(get_at(self.state, path))
        except PathError:
            parse_pointer(path)  # a malformed path is an error even with a default
            self.reads.append(Access(path, False))
            if default is MISSING:
                raise
            return default
        self.reads.append(Access(path, True, copy.deepcopy(value)))
        return value

    def write(self, path: str, value: Any) -> None:
        self.state = set_at(self.state, path, value)
        self.writes.append(Access(path, True, copy.deepcopy(value)))

    def delete(self, path: str) -> None:
        self.state = delete_at(self.state, path)
        self.writes.append(Access(path, False))

    def emit(self, channel: str, payload: Any, *, stream: str = "") -> None:
        """Record a simulated external effect.

        ``stream`` names the destination inside the channel, such as an email recipient. By
        default, order is only significant among effects with the same channel and stream.
        """
        self.effects.append(Effect(channel, stream, copy.deepcopy(payload), self.action_id))


Handler = Callable[[ToolContext, Any], Any]
H = TypeVar("H", bound=Handler)


@dataclass(frozen=True)
class Tool:
    name: str
    args: type[BaseModel]
    handler: Handler
    description: str


class ToolRegistry:
    """Maps tool names to atomic simulated operations."""

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def tool(self, name: str, args: type[BaseModel] = ToolArgs) -> Callable[[H], H]:
        """Decorator that registers ``handler(ctx, args)`` under ``name``."""

        def register(handler: H) -> H:
            if name in self._tools:
                raise OrderRiftError(f"tool {name!r} is already registered")
            doc = (handler.__doc__ or "").strip().split("\n")[0]
            self._tools[name] = Tool(name, args, handler, doc)
            return handler

        return register

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return sorted(self._tools)

    def __iter__(self) -> Any:
        return iter(self._tools[name] for name in self.names())


def check_json_value(value: Any) -> Any:
    """Return a detached copy of ``value``, or raise if it is not plain JSON data."""
    canonical_json(value)
    return copy.deepcopy(value)


def load_tools(path: str | Path, registry: ToolRegistry) -> None:
    """Import a Python file and call its ``register(registry)`` function.

    This executes the file. Only load tool modules you trust.
    """
    file = Path(path)
    spec = importlib.util.spec_from_file_location(f"orderrift_tools_{file.stem}", file)
    if spec is None or spec.loader is None or not file.is_file():
        raise OrderRiftError(f"cannot load tools from {file}: expected a Python file")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:
        raise OrderRiftError(f"cannot load tools from {file}: {exc!r}") from exc
    register = getattr(module, "register", None)
    if not callable(register):
        raise OrderRiftError(f"{file} does not define a register(registry) function")
    register(registry)
