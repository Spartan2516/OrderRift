"""Isolated application state addressed by JSON Pointers (RFC 6901).

State is a persistent (immutable by convention) tree. A write copies only the containers along
the path and returns a new root, so every earlier root remains a valid checkpoint. This is what
lets the explorer rewind to a shared schedule prefix without copying the whole state.
"""

from __future__ import annotations

import copy
import hashlib
import json
from typing import Any

from .errors import PathError

MISSING: Any = type("Missing", (), {"__repr__": lambda self: "<missing>"})()


def parse_pointer(pointer: str) -> tuple[str, ...]:
    """Split a JSON Pointer into unescaped segments. The empty string is the document root."""
    if pointer == "":
        return ()
    if not pointer.startswith("/"):
        raise PathError(f"path {pointer!r} must be empty or start with '/'")
    return tuple(p.replace("~1", "/").replace("~0", "~") for p in pointer[1:].split("/"))


def format_pointer(parts: tuple[str, ...]) -> str:
    return "".join("/" + p.replace("~", "~0").replace("/", "~1") for p in parts)


def _index(container: list[Any], part: str) -> int | None:
    """Return a valid list index for ``part``, or None. Leading zeros and signs are rejected."""
    if not (part.isascii() and part.isdigit()) or (len(part) > 1 and part[0] == "0"):
        return None
    index = int(part)
    return index if index < len(container) else None


def get_at(root: Any, pointer: str, default: Any = MISSING) -> Any:
    """Look up ``pointer``. Returns the live object, so callers must not mutate it."""
    node = root
    for part in parse_pointer(pointer):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and (index := _index(node, part)) is not None:
            node = node[index]
        elif default is MISSING:
            raise PathError(f"path {pointer!r} does not exist")
        else:
            return default
    return node


def set_at(root: Any, pointer: str, value: Any) -> Any:
    """Return a new root with ``value`` at ``pointer``, creating missing parent objects.

    ``-`` as the final segment appends to a list, as in JSON Patch.
    """
    parts = parse_pointer(pointer)

    def build(node: Any, depth: int) -> Any:
        if depth == len(parts):
            return copy.deepcopy(value)
        part = parts[depth]
        if isinstance(node, list):
            items = list(node)
            if part == "-" and depth == len(parts) - 1:
                items.append(copy.deepcopy(value))
                return items
            index = _index(node, part)
            if index is None:
                raise PathError(f"path {pointer!r}: {part!r} is not an index of the list")
            items[index] = build(node[index], depth + 1)
            return items
        if isinstance(node, dict):
            return {**node, part: build(node.get(part, {}), depth + 1)}
        raise PathError(f"path {pointer!r}: cannot descend into {type(node).__name__}")

    return build(root, 0)


def delete_at(root: Any, pointer: str) -> Any:
    """Return a new root without the value at ``pointer``. Raises PathError if it is absent."""
    parts = parse_pointer(pointer)
    if not parts:
        raise PathError("cannot delete the state root")
    get_at(root, pointer)

    def build(node: Any, depth: int) -> Any:
        part = parts[depth]
        last = depth == len(parts) - 1
        if isinstance(node, list):
            index = int(part)
            if last:
                return node[:index] + node[index + 1 :]
            return [build(v, depth + 1) if i == index else v for i, v in enumerate(node)]
        if last:
            return {k: v for k, v in node.items() if k != part}
        return {**node, part: build(node[part], depth + 1)}

    return build(root, 0)


def canonical_json(value: Any) -> str:
    """Serialize with a stable key order so equal values always produce equal text."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def digest(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8", "surrogatepass")).hexdigest()


def json_equal(a: Any, b: Any) -> bool:
    """Strict JSON equality. Unlike ``==``, this distinguishes ``1`` from ``true`` and ``1.0``."""
    return a is b or canonical_json(a) == canonical_json(b)
