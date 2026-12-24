"""Command line interface.

Exit codes: 0 consistent, 1 problem found, 2 invalid input or usage, 3 inconclusive because
exploration was bounded. When several workflows are checked, the most serious code wins.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import webbrowser
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ._version import __version__
from .builtin_tools import builtin_registry
from .engine import Execution, Simulator, run_schedule
from .errors import OrderRiftError, WorkflowError
from .examples import example_names, example_source, load_example
from .explore import ExploreOptions
from .models import Workflow, load_workflow
from .report import Report, analyze, trace_of
from .state import canonical_json
from .tools import ToolRegistry, load_tools

EXAMPLE_PREFIX = "example:"
EXIT_OK, EXIT_PROBLEM, EXIT_INVALID, EXIT_INCONCLUSIVE = 0, 1, 2, 3
#: Later entries win when several workflows are checked in one run.
_SEVERITY = (EXIT_OK, EXIT_INCONCLUSIVE, EXIT_PROBLEM, EXIT_INVALID)


def _load(source: str) -> Workflow:
    if source.startswith(EXAMPLE_PREFIX):
        return load_example(source.removeprefix(EXAMPLE_PREFIX))
    return load_workflow(source)


def _registry(args: argparse.Namespace) -> ToolRegistry:
    registry = builtin_registry()
    for path in args.tools:
        load_tools(path, registry)
    return registry


def _options(args: argparse.Namespace) -> ExploreOptions:
    return ExploreOptions(max_schedules=args.max_schedules, seed=args.seed)


def _order(schedule: Sequence[str]) -> str:
    return " -> ".join(schedule)


def format_report(report: Report, source: str, seconds: float) -> str:
    stats = report.exploration
    total = "an unknown number of" if stats.total_orders is None else f"{stats.total_orders:,}"
    mode = "exhaustive" if stats.exhaustive else f"BOUNDED, {stats.sampling}, seed {stats.seed}"
    lines = [
        f"{report.workflow.title or report.workflow.name}  [{source}]",
        f"  verdict      {report.verdict.upper()}: {report.summary}",
        f"  explored     {stats.explored:,} of {total} valid orders ({mode}) in {seconds:.3f}s",
        f"  outcomes     {report.distinct_outcomes:,} distinct; "
        f"{report.inconsistent_schedules:,} orders disagree with the baseline",
    ]
    for check in report.assertions:
        if check.failed_schedules:
            lines.append(
                f"  assertion    FAILED in {check.failed_schedules:,} of {stats.explored:,}: "
                f"{check.description} ({check.failures[0].detail})"
            )
    if report.assertions and not any(c.failed_schedules for c in report.assertions):
        lines.append(f"  assertions   all {len(report.assertions)} passed in every explored order")
    if ce := report.counterexample:
        lines += [
            f"  race         {ce.racing_actions[0]} <-> {ce.racing_actions[1]}",
            f"    A: {_order(ce.a.schedule)}",
            f"    B: {_order(ce.b.schedule)}",
        ]
        if ce.first_divergence:
            lines.append(f"    first divergence: {ce.first_divergence.explanation}")
        for label, trace in (("A", ce.a), ("B", ce.b)):
            lines.append(
                f"    replay {label}: orderrift replay {source} "
                f"--schedule {','.join(trace.schedule)}"
            )
    for suggestion in report.suggestions:
        edges = ", ".join(f"{d.after} depends on {d.before}" for d in suggestion.add_dependencies)
        lines.append(f"  fix          [{suggestion.status}] {edges}. {suggestion.reason}")
    if not report.suggestions and report.suggestion_note:
        lines.append(f"  fix          {report.suggestion_note}")
    return "\n".join(lines)


def _write_json(target: str, value: Any) -> None:
    text = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    if target == "-":
        sys.stdout.write(text)
    else:
        try:
            Path(target).write_text(text, encoding="utf-8", newline="\n")
        except OSError as exc:
            raise OrderRiftError(f"cannot write {target}: {exc}") from None


def _print_error(source: str, exc: OrderRiftError) -> None:
    problems = exc.problems if isinstance(exc, WorkflowError) else [str(exc)]
    for problem in problems:
        print(f"{source}: error: {problem}", file=sys.stderr)


def cmd_check(args: argparse.Namespace) -> int:
    registry = _registry(args)
    codes = []
    reports = []
    for source in args.workflows:
        try:
            workflow = _load(source)
            started = time.perf_counter()
            report = analyze(workflow, registry, _options(args), suggest=not args.no_suggest)
            elapsed = time.perf_counter() - started
        except OrderRiftError as exc:
            _print_error(source, exc)
            codes.append(EXIT_INVALID)
            continue
        reports.append(report)
        code = report.exit_code
        codes.append(EXIT_OK if code == EXIT_INCONCLUSIVE and args.allow_bounded else code)
        if args.json != "-":
            print(format_report(report, source, elapsed), end="\n\n")
    if args.json:
        dumped = [r.model_dump(mode="json") for r in reports]
        _write_json(args.json, dumped[0] if len(args.workflows) == 1 and dumped else dumped)
    return max(codes, key=_SEVERITY.index)


def cmd_validate(args: argparse.Namespace) -> int:
    code = EXIT_OK
    registry = _registry(args)
    for source in args.workflows:
        try:
            workflow = _load(source)
            # Binding the workflow to its tools also checks tool names and literal arguments.
            Simulator(workflow, registry)
            print(f"{source}: valid ({len(workflow.actions)} actions)")
        except OrderRiftError as exc:
            _print_error(source, exc)
            code = EXIT_INVALID
    return code


def format_trace(execution: Execution) -> str:
    lines = []
    for number, step in enumerate(execution.steps, start=1):
        outcome = step.error if step.error else canonical_json(step.result)
        lines.append(f"{number:>3}. {step.action} ({step.tool}) {step.status}: {outcome}")
        for access in step.reads:
            value = canonical_json(access.value) if access.exists else "<missing>"
            lines.append(f"       read   {access.path} = {value}")
        for access in step.writes:
            value = canonical_json(access.value) if access.exists else "<deleted>"
            lines.append(f"       write  {access.path} = {value}")
        for effect in step.effects:
            stream = f"[{effect.stream}]" if effect.stream else ""
            lines.append(f"       effect {effect.channel}{stream} {canonical_json(effect.payload)}")
    lines.append(f"final state: {canonical_json(execution.state)}")
    return "\n".join(lines)


def cmd_replay(args: argparse.Namespace) -> int:
    schedule = tuple(s.strip() for s in args.schedule.split(","))
    execution = run_schedule(_load(args.workflow), _registry(args), schedule)
    if args.json:
        _write_json(args.json, trace_of(execution).model_dump(mode="json"))
    if args.json != "-":
        print(format_trace(execution))
    return EXIT_OK


def cmd_fix(args: argparse.Namespace) -> int:
    workflow = _load(args.workflow)
    report = analyze(workflow, _registry(args), _options(args))
    if report.verdict in ("consistent", "inconclusive"):
        print(f"{report.summary} Nothing was written.", file=sys.stderr)
        return report.exit_code
    verified = [s for s in report.suggestions if s.status == "verified"]
    if not verified:
        print(f"No verified fix found. {report.suggestion_note}", file=sys.stderr)
        return EXIT_PROBLEM
    edges = tuple((d.before, d.after) for d in verified[0].add_dependencies)
    fixed = workflow.with_dependencies(edges)
    _write_json(args.output, fixed.model_dump(mode="json", exclude_unset=True))
    for before, after in edges:
        print(f"added: {after} depends on {before}", file=sys.stderr)
    print(verified[0].reason, file=sys.stderr)
    return EXIT_OK


def cmd_examples(args: argparse.Namespace) -> int:
    if args.show:
        sys.stdout.write(example_source(args.show))
        return EXIT_OK
    if args.export:
        target = Path(args.export)
        target.mkdir(parents=True, exist_ok=True)
        for name in example_names():
            file = target / f"{name}.json"
            if file.exists():
                raise OrderRiftError(f"{file} already exists; nothing was overwritten")
            file.write_text(example_source(name), encoding="utf-8", newline="\n")
        print(f"wrote {len(example_names())} workflows to {target}")
        return EXIT_OK
    for name in example_names():
        print(f"{EXAMPLE_PREFIX}{name:<34} {load_example(name).title}")
    return EXIT_OK


def cmd_demo(args: argparse.Namespace) -> int:
    """Check each unsafe example, then its corrected version."""
    registry = builtin_registry()
    print("All tools are simulated. Nothing is sent and no external system is touched.\n")
    for name in example_names():
        started = time.perf_counter()
        report = analyze(load_example(name), registry)
        elapsed = time.perf_counter() - started
        print(format_report(report, EXAMPLE_PREFIX + name, elapsed), end="\n\n")
    return EXIT_OK


def cmd_schema(args: argparse.Namespace) -> int:
    model = Report if args.report else Workflow
    _write_json("-", model.model_json_schema())
    return EXIT_OK


def cmd_ui(args: argparse.Namespace) -> int:
    from .server import assets_available, create_server

    if not assets_available():
        raise OrderRiftError(
            "the visualizer is not built. In a source checkout run "
            "`npm ci && npm run build` in the visualizer directory, then reinstall the package."
        )
    try:
        server = create_server(_registry(args), args.port)
    except OSError as exc:
        raise OrderRiftError(f"cannot listen on port {args.port}: {exc}") from None
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"OrderRift visualizer: {url}  (Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return EXIT_OK


def _positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        value = 0
    if value < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="orderrift",
        description="Find agent workflows whose outcome depends on tool call order.",
        epilog="Exit codes: 0 consistent, 1 problem found, 2 invalid input, 3 inconclusive.",
    )
    parser.add_argument("--version", action="version", version=f"orderrift {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    tools = argparse.ArgumentParser(add_help=False)
    tools.add_argument(
        "--tools",
        action="append",
        default=[],
        metavar="FILE",
        help="Python file defining register(registry). It is executed, so only use trusted files.",
    )
    limits = argparse.ArgumentParser(add_help=False)
    limits.add_argument("--max-schedules", type=_positive, default=10_000, metavar="N")
    limits.add_argument("--seed", type=int, default=0, help="seed for bounded sampling")

    source_help = f"workflow JSON file, or {EXAMPLE_PREFIX}NAME for a bundled one"

    check = commands.add_parser("check", parents=[tools, limits], help="explore workflows")
    check.add_argument("workflows", nargs="+", metavar="WORKFLOW", help=source_help)
    check.add_argument("--json", metavar="FILE", help="write a JSON report ('-' for stdout)")
    check.add_argument("--no-suggest", action="store_true", help="skip the dependency search")
    check.add_argument(
        "--allow-bounded",
        action="store_true",
        help="exit 0 instead of 3 when a bounded exploration finds no problem",
    )
    check.set_defaults(run=cmd_check)

    validate = commands.add_parser("validate", parents=[tools], help="validate without exploring")
    validate.add_argument("workflows", nargs="+", metavar="WORKFLOW", help=source_help)
    validate.set_defaults(run=cmd_validate)

    replay = commands.add_parser("replay", parents=[tools], help="run one schedule step by step")
    replay.add_argument("workflow", metavar="WORKFLOW", help=source_help)
    replay.add_argument("--schedule", required=True, help="comma-separated action ids")
    replay.add_argument("--json", metavar="FILE", help="write the trace ('-' for stdout)")
    replay.set_defaults(run=cmd_replay)

    fix = commands.add_parser(
        "fix", parents=[tools, limits], help="write a copy with verified dependencies added"
    )
    fix.add_argument("workflow", metavar="WORKFLOW", help=source_help)
    fix.add_argument("-o", "--output", default="-", metavar="FILE")
    fix.set_defaults(run=cmd_fix)

    examples = commands.add_parser("examples", help="list, show or export bundled workflows")
    group = examples.add_mutually_exclusive_group()
    group.add_argument("--show", metavar="NAME")
    group.add_argument("--export", metavar="DIR")
    examples.set_defaults(run=cmd_examples)

    demo = commands.add_parser("demo", help="analyze every bundled workflow")
    demo.set_defaults(run=cmd_demo)

    schema = commands.add_parser("schema", help="print the workflow JSON Schema")
    schema.add_argument("--report", action="store_true", help="print the report schema instead")
    schema.set_defaults(run=cmd_schema)

    ui = commands.add_parser("ui", parents=[tools], help="open the local visualizer")
    ui.add_argument("--port", type=int, default=8765, help="0 picks a free port")
    ui.add_argument("--no-browser", action="store_true")
    ui.set_defaults(run=cmd_ui)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Windows consoles and pipes may default to a legacy code page.
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = build_parser().parse_args(argv)
    try:
        return int(args.run(args))
    except OrderRiftError as exc:
        _print_error("orderrift", exc)
        return EXIT_INVALID
