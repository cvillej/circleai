"""Kind-specific Approval resolve effects on Pitch/Dispatch (C06).

Slice leftover supersede/cut rules are stubbed until C08 (Execution).
ADR file writes are deferred until C09 (Knowledge).
"""

from __future__ import annotations

from datetime import UTC, datetime

from circleai.betting.sync import assert_at_most_one_active, sync_pitch_to_bundle
from circleai.consent.errors import ConsentGuardError
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.approval import Approval
from circleai.models.enums import (
    ApprovalKind,
    BetResolution,
    DispatchState,
    GateResolution,
    PitchState,
)
from circleai.models.plan import BetMetadata


def apply_slice_leftovers_stub(
    bundle: RepoPlanBundle,
    *,
    pitch_id: str,
    resolution: str,
) -> None:
    """No-op stub for ship/cut slice leftover rules (C08)."""
    _ = bundle, pitch_id, resolution


def apply_bet_resolve(
    bundle: RepoPlanBundle,
    *,
    approval: Approval,
    resolution: BetResolution,
) -> None:
    """Apply bet gate resolution effects on the target pitch."""
    pitch_id = approval.target_pitch_id
    if pitch_id is None:
        msg = "bet approval missing target_pitch_id"
        raise ConsentGuardError(msg)

    pitch = bundle.plan.pitches.get(pitch_id)
    if pitch is None:
        msg = f"unknown pitch: {pitch_id}"
        raise ConsentGuardError(msg)

    if resolution == BetResolution.APPROVE:
        now = datetime.now(tz=UTC)
        pitch.state = PitchState.ACTIVE
        pitch.bet = BetMetadata(approved_at=now)
        bundle.plan.dispatch.state = DispatchState.AWAIT_DISPATCH
        bundle.plan.dispatch.armed_slice_id = None
    elif resolution == BetResolution.PASS:
        pass  # pitch stays shaped; dispatch unchanged
    elif resolution == BetResolution.RESHAPE:
        pitch.state = PitchState.INTENT
    else:
        msg = f"unsupported bet resolution: {resolution.value}"
        raise ConsentGuardError(msg)

    sync_pitch_to_bundle(bundle, pitch_id, pitch)
    assert_at_most_one_active(bundle.plan)


def apply_ship_cut_resolve(
    bundle: RepoPlanBundle,
    *,
    approval: Approval,
    resolution: GateResolution,
) -> None:
    """Apply ship/cut gate resolution effects on the active pitch."""
    if resolution == GateResolution.REJECT:
        return

    pitch_id = approval.target_pitch_id
    if pitch_id is None:
        msg = "ship/cut approval missing target_pitch_id"
        raise ConsentGuardError(msg)

    pitch = bundle.plan.pitches.get(pitch_id)
    if pitch is None:
        msg = f"unknown pitch: {pitch_id}"
        raise ConsentGuardError(msg)

    now = datetime.now(tz=UTC)
    if approval.kind == ApprovalKind.SHIP:
        pitch.state = PitchState.SHIPPED
        apply_slice_leftovers_stub(bundle, pitch_id=pitch_id, resolution="supersede")
    elif approval.kind == ApprovalKind.CUT:
        pitch.state = PitchState.CUT
        apply_slice_leftovers_stub(bundle, pitch_id=pitch_id, resolution="cut")
    else:
        msg = f"expected ship or cut kind; got {approval.kind.value}"
        raise ConsentGuardError(msg)

    if pitch.bet is None:
        pitch.bet = BetMetadata()
    pitch.bet.closed_at = now

    bundle.plan.dispatch.state = DispatchState.IDLE_NO_BET
    bundle.plan.dispatch.armed_slice_id = None

    sync_pitch_to_bundle(bundle, pitch_id, pitch)
    assert_at_most_one_active(bundle.plan)


def apply_adr_resolve(
    bundle: RepoPlanBundle,
    *,
    approval: Approval,
    resolution: GateResolution,
) -> None:
    """Update Approval only; ADR file/registry writes deferred to C09."""
    _ = bundle, approval, resolution
