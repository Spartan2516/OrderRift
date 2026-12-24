"""Custom simulated tools for OrderRift. See docs/custom-tools.md."""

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
