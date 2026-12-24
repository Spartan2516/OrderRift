# Custom tools and the Python API

A tool is a function that models what a real tool does to state and to the outside world. Put your
tools in a Python file that defines `register(registry)`:

```python
from orderrift import ToolArgs, ToolContext, ToolError, ToolRegistry


class SeatArgs(ToolArgs):
    seat: str
    passenger: str


def register(registry: ToolRegistry) -> None:
    @registry.tool("seat.hold", SeatArgs)
    def hold(ctx: ToolContext, args: SeatArgs) -> dict[str, str]:
        """Hold a seat for a passenger if it is free."""
        holder = ctx.read(f"/seats/{args.seat}", None)
        if holder is not None:
            raise ToolError(f"seat {args.seat} is already held")
        ctx.write(f"/seats/{args.seat}", args.passenger)
        ctx.emit("sms", f"Seat {args.seat} is yours", stream=args.passenger)
        return {"held": args.seat}
```

The complete example is in [`examples/custom_tools`](../examples/custom_tools):

```bash
orderrift check examples/custom_tools/seat_booking.json --tools examples/custom_tools/tools.py
```

`--tools` executes the file you give it. Only use files you trust.

## Writing a useful model

- **Go through the context.** Use `ctx.read`, `ctx.write`, `ctx.delete` and `ctx.emit`. OrderRift
  cannot see anything else a function does.
- **Keep it pure.** Do not use the clock, random numbers, globals or real I/O. If a tool is not
  deterministic, neither are the reports.
- **Model what callers can observe.** Return what the real tool returns, and emit an effect for
  anything that leaves the system. If you leave something out, OrderRift cannot check it.
- **Raise `ToolError` for expected failures**, such as a rejected precondition. The writes and
  effects of that call are discarded. Other exceptions stop the analysis.
- **Pick streams deliberately.** Effects on the same channel and stream are compared in order. Use
  the destination, such as a recipient, as the stream.
- **Split a tool that is not atomic.** If the real tool reads, waits and then writes, model it as two
  actions so that other actions can run in between.

## Python API

```python
from orderrift import ExploreOptions, analyze, builtin_registry, load_workflow

workflow = load_workflow("workflow.json")
report = analyze(workflow, builtin_registry(), ExploreOptions(max_schedules=50_000, seed=7))

assert report.verdict == "consistent", report.model_dump_json(indent=2)
```

`report.verdict` is `consistent`, `order_dependent`, `assertion_failure` or `inconclusive`. This also
works as an ordinary pytest test.
