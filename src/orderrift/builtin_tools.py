"""Built-in simulated tools: a few generic primitives plus those used by the bundled examples.

The domain tools are small models of plausible agent tools. They are deliberately naive about
ordering, because that is the class of bug OrderRift exists to find.
"""

from __future__ import annotations

from typing import Any

from pydantic import Field, JsonValue

from .errors import ToolError
from .tools import ToolArgs, ToolContext, ToolRegistry


class PathArgs(ToolArgs):
    path: str


class SetArgs(PathArgs):
    value: JsonValue


class IncrementArgs(PathArgs):
    by: int = 1


class EmitArgs(ToolArgs):
    channel: str = Field(min_length=1)
    payload: JsonValue = None
    stream: str = ""


class InvoiceUpdateArgs(ToolArgs):
    invoice_id: str
    amount_cents: int = Field(ge=0)


class InvoiceArgs(ToolArgs):
    invoice_id: str


class InventoryAdjustArgs(ToolArgs):
    sku: str
    delta: int


class InventoryReportArgs(ToolArgs):
    report_id: str


class DocumentApproveArgs(ToolArgs):
    document_id: str
    reviewer: str


class DocumentArgs(ToolArgs):
    document_id: str


class RevokeArgs(ToolArgs):
    employee: str


class ShareArgs(ToolArgs):
    document_id: str
    team: str


def _state_get(ctx: ToolContext, args: PathArgs) -> Any:
    """Return the value at a state path."""
    return ctx.read(args.path)


def _state_set(ctx: ToolContext, args: SetArgs) -> Any:
    """Overwrite the value at a state path without reading it."""
    ctx.write(args.path, args.value)
    return {"written": True}


def _state_increment(ctx: ToolContext, args: IncrementArgs) -> Any:
    """Atomically add to a number. Returns the amount applied, not the new total."""
    current = ctx.read(args.path, 0)
    if isinstance(current, bool) or not isinstance(current, int):
        raise ToolError(f"{args.path} is not an integer")
    ctx.write(args.path, current + args.by)
    return {"applied": args.by}


def _state_append(ctx: ToolContext, args: SetArgs) -> Any:
    """Append a value to a list. Final list order depends on execution order."""
    items = ctx.read(args.path, [])
    if not isinstance(items, list):
        raise ToolError(f"{args.path} is not a list")
    ctx.write(args.path, [*items, args.value])
    return {"appended": True}


def _effect_emit(ctx: ToolContext, args: EmitArgs) -> Any:
    """Record a simulated external effect."""
    ctx.emit(args.channel, args.payload, stream=args.stream)
    return {"emitted": True}


def _invoice_update(ctx: ToolContext, args: InvoiceUpdateArgs) -> Any:
    """Change the amount on an invoice."""
    base = f"/invoices/{args.invoice_id}"
    ctx.read(f"{base}/customer")  # fails if the invoice does not exist
    ctx.write(f"{base}/amount_cents", args.amount_cents)
    return {"updated": args.invoice_id}


def _invoice_send(ctx: ToolContext, args: InvoiceArgs) -> Any:
    """Email the invoice as it currently stands and mark it sent."""
    base = f"/invoices/{args.invoice_id}"
    customer = ctx.read(f"{base}/customer")
    amount = ctx.read(f"{base}/amount_cents")
    ctx.emit(
        "email",
        {"to": customer, "invoice_id": args.invoice_id, "amount_cents": amount},
        stream=customer,
    )
    ctx.write(f"{base}/status", "sent")
    return {"queued": True}


def _inventory_adjust(ctx: ToolContext, args: InventoryAdjustArgs) -> Any:
    """Add or remove stock. Rejects adjustments that would go below zero."""
    path = f"/inventory/{args.sku}/on_hand"
    updated = ctx.read(path) + args.delta
    if updated < 0:
        raise ToolError(f"insufficient stock for {args.sku}")
    ctx.write(path, updated)
    return {"applied": args.delta}


def _inventory_report(ctx: ToolContext, args: InventoryReportArgs) -> Any:
    """Snapshot stock levels into a stored report and return the totals."""
    inventory = ctx.read("/inventory")
    lines = {sku: item["on_hand"] for sku, item in sorted(inventory.items())}
    report = {"lines": lines, "total_units": sum(lines.values())}
    ctx.write(f"/reports/{args.report_id}", report)
    return report


def _document_approve(ctx: ToolContext, args: DocumentApproveArgs) -> Any:
    """Record a reviewer's approval."""
    base = f"/documents/{args.document_id}"
    ctx.read(f"{base}/title")
    ctx.write(f"{base}/approved_by", args.reviewer)
    return {"approved": True}


def _document_publish(ctx: ToolContext, args: DocumentArgs) -> Any:
    """Publish a document. Fails unless it has been approved."""
    base = f"/documents/{args.document_id}"
    if ctx.read(f"{base}/approved_by", None) is None:
        raise ToolError(f"{args.document_id} has not been approved")
    ctx.write(f"{base}/published", True)
    ctx.emit("website", {"document_id": args.document_id, "title": ctx.read(f"{base}/title")})
    return {"published": True}


def _access_revoke(ctx: ToolContext, args: RevokeArgs) -> Any:
    """Deactivate an employee. Does not revisit grants that were already made."""
    path = f"/employees/{args.employee}/active"
    ctx.read(path)
    ctx.write(path, False)
    return {"revoked": args.employee}


def _document_share(ctx: ToolContext, args: ShareArgs) -> Any:
    """Grant every active member of a team access to a document and notify them."""
    employees = ctx.read("/employees")
    members = sorted(
        name for name, e in employees.items() if e["active"] and args.team in e["teams"]
    )
    ctx.write(f"/documents/{args.document_id}/shared_with", members)
    for name in members:
        ctx.emit("share_notice", {"to": name, "document_id": args.document_id}, stream=name)
    return {"shared": args.document_id}


def builtin_registry() -> ToolRegistry:
    """Return a fresh registry containing the built-in tools."""
    registry = ToolRegistry()
    registry.tool("state.get", PathArgs)(_state_get)
    registry.tool("state.set", SetArgs)(_state_set)
    registry.tool("state.increment", IncrementArgs)(_state_increment)
    registry.tool("state.append", SetArgs)(_state_append)
    registry.tool("effect.emit", EmitArgs)(_effect_emit)
    registry.tool("invoice.update", InvoiceUpdateArgs)(_invoice_update)
    registry.tool("invoice.send", InvoiceArgs)(_invoice_send)
    registry.tool("inventory.adjust", InventoryAdjustArgs)(_inventory_adjust)
    registry.tool("inventory.report", InventoryReportArgs)(_inventory_report)
    registry.tool("document.approve", DocumentApproveArgs)(_document_approve)
    registry.tool("document.publish", DocumentArgs)(_document_publish)
    registry.tool("access.revoke", RevokeArgs)(_access_revoke)
    registry.tool("document.share", ShareArgs)(_document_share)
    return registry
