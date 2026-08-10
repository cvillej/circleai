"""Dispatch arm/start guard checks (C07)."""

from __future__ import annotations

from circleai.betting.sync import active_pitch_id
from circleai.consent.guards import has_blocking_approval
from circleai.dispatch.errors import DispatchGuardError
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.enums import Actor, DispatchState, SliceState
from circleai.models.plan import Plan


def assert_arm_human(actor: Actor | None) -> None:
    """Reject arm_dispatch / disarm unless actor is human."""
    if actor != Actor.HUMAN:
        msg = "arm_dispatch requires actor=human"
        raise DispatchGuardError(msg)


def assert_active_pitch(plan: Plan) -> str:
    """Return the active pitch id or raise."""
    pitch_id = active_pitch_id(plan)
    if pitch_id is None:
        msg = "arm_dispatch requires an active pitch"
        raise DispatchGuardError(msg)
    return pitch_id


def assert_no_blocking_approval(bundle: RepoPlanBundle) -> None:
    """Reject when a pending bet/ship/cut Approval blocks arm/start."""
    if has_blocking_approval(bundle):
        msg = "blocking approval pending"
        raise DispatchGuardError(msg)


def assert_no_claim(plan: Plan) -> None:
    """Reject arm when a slice is already claimed."""
    if plan.session_claim is not None:
        msg = "cannot arm while a slice is claimed"
        raise DispatchGuardError(msg)


def open_slices_in_backlog(plan: Plan) -> list[str]:
    """Return open slice ids in backlog order."""
    return [
        slice_id
        for slice_id in plan.backlog_order
        if (record := plan.slices.get(slice_id)) is not None
        and record.state == SliceState.OPEN
    ]


def resolve_arm_target(plan: Plan, slice_id: str | None = None) -> str:
    """Resolve the slice to arm (default: head open in backlog order)."""
    if slice_id is not None:
        record = plan.slices.get(slice_id)
        if record is None:
            msg = f"unknown slice: {slice_id}"
            raise DispatchGuardError(msg)
        if record.state != SliceState.OPEN:
            msg = f"slice {slice_id} must be open; got {record.state.value}"
            raise DispatchGuardError(msg)
        return slice_id

    open_slices = open_slices_in_backlog(plan)
    if not open_slices:
        msg = "no open slice in backlog to arm"
        raise DispatchGuardError(msg)
    return open_slices[0]


def assert_await_dispatch(plan: Plan) -> None:
    """Require Dispatch await_dispatch before arming."""
    if plan.dispatch.state != DispatchState.AWAIT_DISPATCH:
        msg = f"arm_dispatch requires await_dispatch; got {plan.dispatch.state.value}"
        raise DispatchGuardError(msg)


def assert_dispatch_armed(plan: Plan) -> None:
    """Require Dispatch dispatch_armed before disarm."""
    if plan.dispatch.state != DispatchState.DISPATCH_ARMED:
        msg = f"disarm requires dispatch_armed; got {plan.dispatch.state.value}"
        raise DispatchGuardError(msg)


def assert_start_requires_arm(plan: Plan, slice_id: str) -> None:
    """Reject start_slice when dispatch is not armed for the target slice."""
    if plan.dispatch.state != DispatchState.DISPATCH_ARMED:
        msg = "start_slice requires dispatch_armed"
        raise DispatchGuardError(msg)
    if plan.dispatch.armed_slice_id != slice_id:
        armed = plan.dispatch.armed_slice_id
        msg = f"start_slice slice_id {slice_id} does not match armed {armed}"
        raise DispatchGuardError(msg)


def start_slice_armed(plan: Plan, slice_id: str) -> bool:
    """Return True when ``slice_id`` matches the armed dispatch target."""
    try:
        assert_start_requires_arm(plan, slice_id)
    except DispatchGuardError:
        return False
    return True
