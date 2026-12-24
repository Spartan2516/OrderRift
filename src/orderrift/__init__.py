"""OrderRift: deterministic schedule exploration for AI agent tool workflows."""

from ._version import __version__
from .builtin_tools import builtin_registry
from .engine import Execution, Simulator, run_schedule
from .errors import (
    OrderRiftError,
    PathError,
    ScheduleError,
    ToolCrashError,
    ToolError,
    WorkflowError,
)
from .explore import ExploreOptions
from .graph import Graph
from .models import Workflow, load_workflow, parse_workflow
from .report import Report, analyze
from .tools import ToolArgs, ToolContext, ToolRegistry

__all__ = [
    "Execution",
    "ExploreOptions",
    "Graph",
    "OrderRiftError",
    "PathError",
    "Report",
    "ScheduleError",
    "Simulator",
    "ToolArgs",
    "ToolContext",
    "ToolCrashError",
    "ToolError",
    "ToolRegistry",
    "Workflow",
    "WorkflowError",
    "__version__",
    "analyze",
    "builtin_registry",
    "load_workflow",
    "parse_workflow",
    "run_schedule",
]
