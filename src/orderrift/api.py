"""The visualizer's requests, independent of how they arrive.

The local server calls this over HTTP. The hosted demo calls it from a web worker, with the same
Python code running in the visitor's browser. It imports nothing that needs a real machine.
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ._version import __version__
from .compare import differences, first_divergence
from .engine import Simulator
from .errors import OrderRiftError, WorkflowError
from .examples import example_names, example_source
from .explore import ExploreOptions
from .models import parse_workflow
from .report import analyze, trace_of
from .tools import ToolRegistry

MAX_UI_SCHEDULES = 50_000


class RequestError(Exception):
    """A request that cannot be answered. ``problems`` is written for the person who sent it."""

    def __init__(self, *problems: str) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow: dict[str, Any]


class AnalyzeRequest(_Request):
    max_schedules: int = Field(default=10_000, ge=1, le=MAX_UI_SCHEDULES)
    seed: int = 0


class CompareRequest(_Request):
    a: list[str]
    b: list[str]


class Api:
    """Answers requests with plain JSON values."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    def info(self) -> Any:
        return {
            "version": __version__,
            "tools": [{"name": t.name, "description": t.description} for t in self.registry],
            "examples": [json.loads(example_source(n)) | {"id": n} for n in example_names()],
        }

    def analyze(self, body: Any) -> Any:
        request = AnalyzeRequest.model_validate(body)
        workflow = parse_workflow(request.workflow)
        options = ExploreOptions(max_schedules=request.max_schedules, seed=request.seed)
        return analyze(workflow, self.registry, options).model_dump(mode="json")

    def compare(self, body: Any) -> Any:
        request = CompareRequest.model_validate(body)
        workflow = parse_workflow(request.workflow)
        simulator = Simulator(workflow, self.registry)
        a, b = simulator.execute(tuple(request.a)), simulator.execute(tuple(request.b))
        divergence = first_divergence(a, b, workflow.comparison)
        return {
            "a": trace_of(a).model_dump(mode="json"),
            "b": trace_of(b).model_dump(mode="json"),
            "differences": [
                d.model_dump(mode="json") for d in differences(a, b, workflow.comparison)
            ],
            "first_divergence": divergence.model_dump(mode="json") if divergence else None,
        }

    def post(self, name: str, body: str | bytes) -> Any:
        """Answer the JSON request ``name``. Raises KeyError if there is no such request."""
        handler = {"analyze": self.analyze, "compare": self.compare}[name]
        try:
            return handler(json.loads(body))
        except WorkflowError as exc:
            raise RequestError(*exc.problems) from exc
        except ValidationError as exc:
            raise RequestError(
                *(
                    f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                    for e in exc.errors(include_url=False)
                )
            ) from exc
        except (OrderRiftError, ValueError, RecursionError) as exc:
            raise RequestError(str(exc) or "invalid JSON") from exc
