"""Execution guard checks — claims, holders, slice state (C08)."""

from __future__ import annotations

from datetime import UTC, datetime

from circleai.betting.sync import active_pitch_id
from circleai.consent.guards import has_blocking_approval
from circleai.dispatch.errors import DispatchGuardError
from circleai.dispatch.guards import assert_start_requires_arm
from circleai.execution.errors import ExecutionGuardError
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.enums import DispatchState, PitchState, SliceState
from circleai.models.plan import Plan, SessionClaim, SliceRecord


def assert_pitch_shaped_or_active(plan: Plan) -> None:
    """Require at least one shaped or active pitch for backlog work."""
    for pitch in plan.pitches.values():
        if pitch.state in (PitchState.SHAPED, PitchState.ACTIVE):
            return
    msg = "backlog_upsert requires a shaped or active pitch"
    raise ExecutionGuardError(msg)


def assert_active_pitch_for_session(plan: Plan) -> str:
    """Return active pitch id or raise."""
    pitch_id = active_pitch_id(plan)
    if pitch_id is None:
        msg = "start_slice requires an active pitch"
        raise ExecutionGuardError(msg)
    return pitch_id


def assert_no_blocking_approval(bundle: RepoPlanBundle) -> None:
    """Reject start when a pending bet/ship/cut Approval blocks."""
    if has_blocking_approval(bundle):
        msg = "blocking approval pending"
        raise ExecutionGuardError(msg)


def assert_at_most_one_claimed(plan: Plan) -> None:
    """Raise if more than one slice is claimed."""
    claimed = [
        slice_id
        for slice_id, record in plan.slices.items()
        if record.state == SliceState.CLAIMED
    ]
    if len(claimed) > 1:
        msg = f"at most one claimed slice repo-wide; found {claimed}"
        raise ExecutionGuardError(msg)


def claim_is_expired(claim: SessionClaim, *, now: datetime | None = None) -> bool:
    """Return True when the SessionClaim lease has expired."""
    current = now or datetime.now(tz=UTC)
    return current >= claim.expires_at


def assert_holder_or_expired(
    plan: Plan,
    *,
    slice_id: str,
    session_id: str,
    now: datetime | None = None,
) -> None:
    """Require session_id matches claim holder unless lease expired."""
    claim = plan.session_claim
    if claim is None:
        msg = "no active session claim"
        raise ExecutionGuardError(msg)
    if claim.slice_id != slice_id:
        msg = f"session claim is for slice {claim.slice_id}, not {slice_id}"
        raise ExecutionGuardError(msg)
    if claim.holder == session_id:
        return
    if claim_is_expired(claim, now=now):
        return
    msg = f"session {session_id} is not the claim holder"
    raise ExecutionGuardError(msg)


def assert_slice_state(record: SliceRecord, *allowed: SliceState, slice_id: str = "") -> None:
    """Require slice record is in one of the allowed states."""
    if record.state not in allowed:
        label = slice_id or "slice"
        allowed_values = ", ".join(state.value for state in allowed)
        msg = f"{label} must be one of [{allowed_values}]; got {record.state.value}"
        raise ExecutionGuardError(msg)


def can_start_slice(
    plan: Plan,
    *,
    slice_id: str,
    session_id: str,
    now: datetime | None = None,
) -> str:
    """Return start mode: ``armed`` or ``reclaim``; raise on guard failure."""
    record = plan.slices.get(slice_id)
    if record is None:
        msg = f"unknown slice: {slice_id}"
        raise ExecutionGuardError(msg)

    claim = plan.session_claim
    if claim is not None and claim.slice_id == slice_id and claim_is_expired(claim, now=now):
        assert_slice_state(record, SliceState.CLAIMED, slice_id=slice_id)
        return "reclaim"

    if plan.session_claim is not None:
        msg = "cannot start while another slice is claimed"
        raise ExecutionGuardError(msg)

    try:
        assert_start_requires_arm(plan, slice_id)
    except DispatchGuardError as exc:
        raise ExecutionGuardError(str(exc)) from exc
    assert_slice_state(record, SliceState.OPEN, slice_id=slice_id)
    return "armed"


def dispatch_allows_start(plan: Plan) -> None:
    """Require Dispatch is armed or reclaiming an expired session."""
    if plan.dispatch.state == DispatchState.DISPATCH_ARMED:
        return
    claim = plan.session_claim
    if claim is not None and claim_is_expired(claim):
        return
    msg = "start_slice requires dispatch_armed or expired reclaim"
    raise ExecutionGuardError(msg)
