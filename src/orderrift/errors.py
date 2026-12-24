"""Exception hierarchy. Everything OrderRift raises on purpose derives from OrderRiftError."""

from __future__ import annotations


class OrderRiftError(Exception):
    """Base class for all expected OrderRift errors."""


class WorkflowError(OrderRiftError):
    """The workflow document is invalid. ``problems`` lists every issue found."""

    def __init__(self, problems: list[str]) -> None:
        self.problems = problems
        super().__init__("; ".join(problems))


class ScheduleError(OrderRiftError):
    """A schedule is not a valid topological order of the workflow."""


class ToolError(OrderRiftError):
    """Raised by a tool to signal a *modeled* failure, such as a rejected precondition.

    The failure becomes part of the outcome. The tool's writes and effects are rolled back and
    actions that depend on it are skipped.
    """


class ToolCrashError(OrderRiftError):
    """A tool raised something other than ToolError, which means the model itself has a bug."""


class PathError(ToolError):
    """A state path does not exist or cannot be traversed."""
