"""Ship/cut leftover rules and replan supersede helpers (C08)."""

from __future__ import annotations

from circleai.execution.errors import ExecutionGuardError
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.enums import SliceState
from circleai.models.plan import Plan, SliceRecord

UNFINISHED_STATES: frozenset[SliceState] = frozenset(
    {
        SliceState.OPEN,
        SliceState.CLAIMED,
        SliceState.BLOCKED,
    }
)


def _is_unfinished(record: SliceRecord) -> bool:
    return record.state in UNFINISHED_STATES


def _clear_claim_if_slice(plan: Plan, slice_id: str) -> None:
    claim = plan.session_claim
    if claim is not None and claim.slice_id == slice_id:
        plan.session_claim = None


def apply_ship_leftovers(bundle: RepoPlanBundle) -> None:
    """Mark unfinished slices superseded on ship approve; done slices immutable."""
    plan = bundle.plan
    for slice_id, record in plan.slices.items():
        if record.state == SliceState.DONE:
            continue
        if _is_unfinished(record):
            record.state = SliceState.SUPERSEDED
            _clear_claim_if_slice(plan, slice_id)
            record.holder = None
            record.claimed_at = None
    _rebuild_backlog_open_only(plan)


def apply_cut_leftovers(
    bundle: RepoPlanBundle,
    *,
    discard: bool = False,
) -> None:
    """Mark unfinished slices cut (or abandoned) on cut approve; done kept."""
    plan = bundle.plan
    terminal = SliceState.ABANDONED if discard else SliceState.CUT
    for slice_id, record in plan.slices.items():
        if record.state == SliceState.DONE:
            continue
        if _is_unfinished(record):
            record.state = terminal
            _clear_claim_if_slice(plan, slice_id)
            record.holder = None
            record.claimed_at = None
            record.blocked_reason = None
    _rebuild_backlog_open_only(plan)


def supersede_unfinished_slices(plan: Plan) -> None:
    """Supersede open/claimed/blocked slices; leave done immutable."""
    for slice_id, record in plan.slices.items():
        if record.state == SliceState.DONE:
            continue
        if _is_unfinished(record):
            record.state = SliceState.SUPERSEDED
            _clear_claim_if_slice(plan, slice_id)
            record.holder = None
            record.claimed_at = None
            record.blocked_reason = None
    _rebuild_backlog_open_only(plan)


def _rebuild_backlog_open_only(plan: Plan) -> None:
    """Keep backlog_order entries that are still open."""
    plan.backlog_order = [
        slice_id
        for slice_id in plan.backlog_order
        if (record := plan.slices.get(slice_id)) is not None
        and record.state == SliceState.OPEN
    ]


def apply_backlog_order(plan: Plan, backlog_order: list[str]) -> None:
    """Validate and apply explicit backlog order for open slices."""
    unknown = [slice_id for slice_id in backlog_order if slice_id not in plan.slices]
    if unknown:
        msg = f"unknown slice ids in backlog_order: {', '.join(unknown)}"
        raise ExecutionGuardError(msg)

    seen: set[str] = set()
    for slice_id in backlog_order:
        if slice_id in seen:
            msg = f"duplicate slice id in backlog_order: {slice_id}"
            raise ExecutionGuardError(msg)
        seen.add(slice_id)

    for index, slice_id in enumerate(backlog_order):
        record = plan.slices[slice_id]
        if record.state != SliceState.OPEN:
            msg = f"backlog_order slice {slice_id} must be open; got {record.state.value}"
            raise ExecutionGuardError(msg)
        record.backlog_position = index

    plan.backlog_order = list(backlog_order)
