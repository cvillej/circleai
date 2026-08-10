"""Kind-specific Approval resolve effects on Pitch/Dispatch (C06).

Slice leftover supersede/cut rules live in Execution (C08).
ADR registry writes are delegated to Knowledge (C09).
"""

from __future__ import annotations

from datetime import UTC, datetime

from circleai.betting.sync import assert_at_most_one_active, sync_pitch_to_bundle
from circleai.consent.errors import ConsentGuardError
from circleai.knowledge.service import apply_adr_resolve as knowledge_apply_adr_resolve
from circleai.execution.leftovers import apply_cut_leftovers, apply_ship_leftovers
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
        apply_ship_leftovers(bundle)
    elif approval.kind == ApprovalKind.CUT:
        pitch.state = PitchState.CUT
        apply_cut_leftovers(bundle)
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
    """Delegate ADR registry writes to Knowledge after gate resolution."""
    knowledge_apply_adr_resolve(bundle, approval=approval, resolution=resolution)
