"""Access to the bundled example workflows.

A corrected version of ``<name>.json`` is stored next to it as ``<name>.fixed.json``.
"""

from __future__ import annotations

from importlib.resources import files

from .errors import OrderRiftError
from .models import Workflow, parse_workflow

_DIR = files("orderrift") / "scenarios"


def example_names() -> list[str]:
    """Names of all bundled workflows, with each corrected version after its original."""
    names = [p.name.removesuffix(".json") for p in _DIR.iterdir() if p.name.endswith(".json")]
    return sorted(names)


def example_source(name: str) -> str:
    if name not in example_names():
        raise OrderRiftError(f"no bundled example {name!r} (see `orderrift examples`)")
    return (_DIR / f"{name}.json").read_text(encoding="utf-8")


def load_example(name: str) -> Workflow:
    return parse_workflow(example_source(name))
