"""Blocking Approval helpers and propose/resolve guard checks (C06)."""

from __future__ import annotations

from circleai.consent.errors import ConsentGuardError
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.approval import Approval, ApprovalDraft
from circleai.models.enums import (
    Actor,
    ApprovalKind,
    ApprovalStatus,
    BetResolution,
    GateResolution,
    PitchState,
)
from circleai.models.plan import Plan

BLOCKING_KINDS: frozenset[ApprovalKind] = frozenset(
    {
        ApprovalKind.BET,
        ApprovalKind.SHIP,
        ApprovalKind.CUT,
    }
)


def is_blocking_kind(kind: ApprovalKind) -> bool:
    """Return True when a pending Approval of this kind blocks arm/start."""
    return kind in BLOCKING_KINDS


def has_blocking_approval(bundle: RepoPlanBundle) -> bool:
    """Return True when any pending bet/ship/cut Approval exists."""
    return bool(blocking_approval_ids(bundle))


def blocking_approval_ids(bundle: RepoPlanBundle) -> list[str]:
    """Return ids of pending blocking Approvals (bet, ship, cut)."""
    return [
        approval_id
        for approval_id in bundle.plan.approvals_index
        if (approval := bundle.approvals.get(approval_id)) is not None
        and approval.status == ApprovalStatus.PENDING
        and is_blocking_kind(approval.kind)
    ]


def pending_approval_for_pitch(
    bundle: RepoPlanBundle,
    *,
    kind: ApprovalKind,
    pitch_id: str,
) -> Approval | None:
    """Return a pending Approval of ``kind`` targeting ``pitch_id``, if any."""
    for approval_id in bundle.plan.approvals_index:
        approval = bundle.approvals.get(approval_id)
        if approval is None:
            continue
        if (
            approval.kind == kind
            and approval.status == ApprovalStatus.PENDING
            and approval.target_pitch_id == pitch_id
        ):
            return approval
    return None


def assert_resolve_human(actor: Actor | None) -> None:
    """Reject resolve_gate unless actor is human."""
    if actor != Actor.HUMAN:
        msg = "resolve_gate requires actor=human"
        raise ConsentGuardError(msg)


def assert_bet_resolution(resolution: BetResolution | GateResolution) -> BetResolution:
    """Validate resolution for kind=bet (no reject)."""
    if isinstance(resolution, GateResolution):
        msg = "bet gates accept approve, pass, or reshape only (no reject)"
        raise ConsentGuardError(msg)
    return resolution


def assert_gate_resolution(resolution: BetResolution | GateResolution) -> GateResolution:
    """Validate resolution for ship/cut/ADR gates (approve or reject only)."""
    if isinstance(resolution, BetResolution):
        msg = f"gate resolution must be approve or reject; got {resolution.value}"
        raise ConsentGuardError(msg)
    return resolution


def assert_adr_draft_present(draft: ApprovalDraft | dict | None, *, kind: ApprovalKind) -> None:
    """Require draft payload for ADR create/supersede proposals."""
    if kind not in (ApprovalKind.ADR_CREATE, ApprovalKind.ADR_SUPERSEDE):
        return
    if draft is None:
        msg = f"draft is required for propose_gate(kind={kind.value})"
        raise ConsentGuardError(msg)
    if isinstance(draft, ApprovalDraft):
        if not draft.title.strip():
            msg = f"draft.title is required for propose_gate(kind={kind.value})"
            raise ConsentGuardError(msg)
    elif isinstance(draft, dict) and not str(draft.get("title", "")).strip():
        msg = f"draft.title is required for propose_gate(kind={kind.value})"
        raise ConsentGuardError(msg)


def assert_active_pitch(plan: Plan, pitch_id: str) -> None:
    """Require pitch exists and is active."""
    pitch = plan.pitches.get(pitch_id)
    if pitch is None:
        msg = f"unknown pitch: {pitch_id}"
        raise ConsentGuardError(msg)
    if pitch.state != PitchState.ACTIVE:
        msg = f"pitch {pitch_id} must be active; got {pitch.state.value}"
        raise ConsentGuardError(msg)


def assert_shaped_pitch(plan: Plan, pitch_id: str) -> None:
    """Require pitch exists and is shaped."""
    pitch = plan.pitches.get(pitch_id)
    if pitch is None:
        msg = f"unknown pitch: {pitch_id}"
        raise ConsentGuardError(msg)
    if pitch.state != PitchState.SHAPED:
        msg = f"pitch {pitch_id} must be shaped; got {pitch.state.value}"
        raise ConsentGuardError(msg)
