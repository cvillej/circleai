"""Consent service — Approval propose/resolve machine (C06)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from circleai.betting.eligibility import deps_shipped, head_eligible_shaped_pitch_id
from circleai.betting.sync import active_pitch_id
from circleai.consent.effects import apply_adr_resolve, apply_bet_resolve, apply_ship_cut_resolve
from circleai.consent.errors import ConsentGuardError
from circleai.consent.guards import (
    assert_active_pitch,
    assert_adr_draft_present,
    assert_bet_resolution,
    assert_gate_resolution,
    assert_resolve_human,
    assert_shaped_pitch,
    pending_approval_for_pitch,
)
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.approval import Approval, ApprovalDraft
from circleai.models.enums import (
    Actor,
    ApprovalKind,
    ApprovalStatus,
    BetResolution,
    GateResolution,
    RejectionCode,
)
from circleai.models.envelopes import RejectionEnvelope, SuccessEnvelope
from circleai.plan_integrity import PlanIntegrity
from circleai.process_memory import record_propose_gate, record_resolve_gate


def _resolve_actor(actor: Actor | str | None) -> Actor | None:
    if actor is None:
        return None
    if isinstance(actor, Actor):
        return actor
    return Actor(actor)


def _resolve_kind(kind: ApprovalKind | str) -> ApprovalKind:
    if isinstance(kind, ApprovalKind):
        return kind
    return ApprovalKind(kind)


def _resolve_bet_resolution(resolution: BetResolution | GateResolution | str) -> BetResolution:
    if isinstance(resolution, BetResolution):
        return resolution
    if isinstance(resolution, GateResolution):
        msg = "bet gates accept approve, pass, or reshape only (no reject)"
        raise ConsentGuardError(msg)
    return BetResolution(resolution)


def _resolve_gate_resolution(resolution: BetResolution | GateResolution | str) -> GateResolution:
    if isinstance(resolution, GateResolution):
        return resolution
    if isinstance(resolution, BetResolution):
        msg = f"gate resolution must be approve or reject; got {resolution.value}"
        raise ConsentGuardError(msg)
    return GateResolution(resolution)


def _normalize_draft(draft: ApprovalDraft | dict[str, Any] | None) -> ApprovalDraft | None:
    if draft is None:
        return None
    if isinstance(draft, ApprovalDraft):
        return draft
    return ApprovalDraft.model_validate(draft)


def _reject_guard(
    integrity: PlanIntegrity,
    message: str,
    *,
    actor: Actor | None = None,
    code: RejectionCode = RejectionCode.GUARD_FAILED,
) -> RejectionEnvelope:
    bundle = integrity._load_bundle()
    return RejectionEnvelope(
        code=code,
        message=message,
        actor=actor,
        revision=bundle.manifest.revision,
        dirty=bundle.plan.dirty,
        dirty_reason=bundle.plan.dirty_reason,
    )


def sync_approval_to_bundle(bundle: RepoPlanBundle, approval: Approval) -> None:
    """Dual-write an Approval into ``bundle.approvals`` and ``plan.approvals_index``."""
    bundle.approvals[approval.id] = approval
    if approval.id not in bundle.plan.approvals_index:
        bundle.plan.approvals_index.append(approval.id)


def _validate_bet_propose(
    bundle: RepoPlanBundle,
    *,
    target_pitch_id: str | None,
) -> str:
    resolved_target = target_pitch_id or head_eligible_shaped_pitch_id(bundle.plan)
    if resolved_target is None:
        msg = "no head-eligible shaped pitch for bet proposal"
        raise ConsentGuardError(msg)

    assert_shaped_pitch(bundle.plan, resolved_target)

    if active_pitch_id(bundle.plan) is not None:
        msg = "cannot propose bet while another pitch is active"
        raise ConsentGuardError(msg)

    pitch = bundle.plan.pitches[resolved_target]
    if not deps_shipped(bundle.plan, pitch):
        msg = f"pitch {resolved_target} has unshipped dependencies"
        raise ConsentGuardError(msg)

    if pending_approval_for_pitch(bundle, kind=ApprovalKind.BET, pitch_id=resolved_target):
        msg = f"pending bet approval already exists for pitch {resolved_target}"
        raise ConsentGuardError(msg)

    return resolved_target


def _validate_ship_cut_propose(
    bundle: RepoPlanBundle,
    *,
    kind: ApprovalKind,
    target_pitch_id: str | None,
) -> str:
    active_id = active_pitch_id(bundle.plan)
    if active_id is None:
        msg = f"no active pitch for propose_gate(kind={kind.value})"
        raise ConsentGuardError(msg)

    resolved_target = target_pitch_id or active_id
    if resolved_target != active_id:
        msg = f"ship/cut must target the active pitch ({active_id})"
        raise ConsentGuardError(msg)

    assert_active_pitch(bundle.plan, resolved_target)

    if pending_approval_for_pitch(bundle, kind=kind, pitch_id=resolved_target):
        msg = f"pending {kind.value} approval already exists for pitch {resolved_target}"
        raise ConsentGuardError(msg)

    return resolved_target


def _validate_adr_propose(
    bundle: RepoPlanBundle,
    *,
    kind: ApprovalKind,
    target_adr_id: str | None,
    draft: ApprovalDraft | None,
) -> None:
    assert_adr_draft_present(draft, kind=kind)

    if kind == ApprovalKind.ADR_DEPRECATE:
        if not target_adr_id:
            msg = "target_adr_id is required for propose_gate(kind=adr_deprecate)"
            raise ConsentGuardError(msg)
        if target_adr_id not in bundle.plan.adrs_index and target_adr_id not in bundle.adrs:
            msg = f"unknown adr target: {target_adr_id}"
            raise ConsentGuardError(msg)

    if kind == ApprovalKind.ADR_SUPERSEDE:
        if not target_adr_id:
            msg = "target_adr_id is required for propose_gate(kind=adr_supersede)"
            raise ConsentGuardError(msg)
        if target_adr_id not in bundle.plan.adrs_index and target_adr_id not in bundle.adrs:
            msg = f"unknown adr target: {target_adr_id}"
            raise ConsentGuardError(msg)


def propose_gate(
    integrity: PlanIntegrity,
    *,
    kind: ApprovalKind | str,
    expected_revision: int,
    actor: Actor | str | None = None,
    approval_id: str | None = None,
    target_pitch_id: str | None = None,
    target_adr_id: str | None = None,
    draft: ApprovalDraft | dict[str, Any] | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Create a pending Approval gate (durable SOR)."""
    resolved_actor = _resolve_actor(actor)
    resolved_kind = _resolve_kind(kind)
    normalized_draft = _normalize_draft(draft)

    bundle = integrity._load_bundle()
    resolved_pitch_id: str | None = target_pitch_id

    try:
        if resolved_kind == ApprovalKind.BET:
            resolved_pitch_id = _validate_bet_propose(bundle, target_pitch_id=target_pitch_id)
        elif resolved_kind in (ApprovalKind.SHIP, ApprovalKind.CUT):
            resolved_pitch_id = _validate_ship_cut_propose(
                bundle,
                kind=resolved_kind,
                target_pitch_id=target_pitch_id,
            )
        elif resolved_kind in (
            ApprovalKind.ADR_CREATE,
            ApprovalKind.ADR_DEPRECATE,
            ApprovalKind.ADR_SUPERSEDE,
        ):
            _validate_adr_propose(
                bundle,
                kind=resolved_kind,
                target_adr_id=target_adr_id,
                draft=normalized_draft,
            )
        else:
            msg = f"unknown approval kind: {resolved_kind.value}"
            raise ConsentGuardError(msg)
    except ConsentGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=resolved_actor)

    new_approval_id = approval_id or uuid.uuid4().hex[:12]
    now = datetime.now(tz=UTC)

    def mutate(bundle: RepoPlanBundle) -> None:
        if resolved_kind == ApprovalKind.BET:
            pitch_id = _validate_bet_propose(bundle, target_pitch_id=resolved_pitch_id)
        elif resolved_kind in (ApprovalKind.SHIP, ApprovalKind.CUT):
            pitch_id = _validate_ship_cut_propose(
                bundle,
                kind=resolved_kind,
                target_pitch_id=resolved_pitch_id,
            )
        else:
            pitch_id = resolved_pitch_id
            _validate_adr_propose(
                bundle,
                kind=resolved_kind,
                target_adr_id=target_adr_id,
                draft=normalized_draft,
            )

        if new_approval_id in bundle.approvals:
            msg = f"approval id already exists: {new_approval_id}"
            raise ConsentGuardError(msg)

        approval = Approval(
            id=new_approval_id,
            kind=resolved_kind,
            status=ApprovalStatus.PENDING,
            target_pitch_id=pitch_id,
            target_adr_id=target_adr_id,
            draft=normalized_draft,
            proposed_at=now,
            proposer_actor=resolved_actor,
        )
        sync_approval_to_bundle(bundle, approval)
        record_propose_gate(
            bundle,
            body=f"Proposed {resolved_kind.value} gate {new_approval_id}",
            payload={
                "approval_id": new_approval_id,
                "kind": resolved_kind.value,
                "target_pitch_id": pitch_id,
                "target_adr_id": target_adr_id,
                "actor": resolved_actor.value if resolved_actor else None,
            },
        )

    return integrity.run_durable_mutator(
        action="propose_gate",
        expected_revision=expected_revision,
        mutate=mutate,
        actor=resolved_actor,
    )


def resolve_gate(
    integrity: PlanIntegrity,
    *,
    approval_id: str,
    resolution: BetResolution | GateResolution | str,
    expected_revision: int,
    actor: Actor | str | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Resolve a pending Approval gate (human-only, durable SOR)."""
    resolved_actor = _resolve_actor(actor)

    if resolved_actor != Actor.HUMAN:
        return _reject_guard(
            integrity,
            "resolve_gate requires actor=human",
            actor=resolved_actor,
            code=RejectionCode.ILLEGAL_ACTOR,
        )

    bundle = integrity._load_bundle()
    approval = bundle.approvals.get(approval_id)
    if approval is None:
        return _reject_guard(integrity, f"unknown approval: {approval_id}", actor=resolved_actor)

    if approval.status != ApprovalStatus.PENDING:
        return _reject_guard(
            integrity,
            f"approval {approval_id} is not pending (status={approval.status.value})",
            actor=resolved_actor,
        )

    try:
        if approval.kind == ApprovalKind.BET:
            bet_resolution = assert_bet_resolution(_resolve_bet_resolution(resolution))
        else:
            gate_resolution = assert_gate_resolution(_resolve_gate_resolution(resolution))
    except ConsentGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=resolved_actor)

    def mutate(bundle: RepoPlanBundle) -> None:
        assert_resolve_human(resolved_actor)

        current = bundle.approvals.get(approval_id)
        if current is None:
            msg = f"unknown approval: {approval_id}"
            raise ConsentGuardError(msg)
        if current.status != ApprovalStatus.PENDING:
            msg = f"approval {approval_id} is not pending"
            raise ConsentGuardError(msg)

        now = datetime.now(tz=UTC)

        if current.kind == ApprovalKind.BET:
            bet_resolution = assert_bet_resolution(_resolve_bet_resolution(resolution))
            current.status = ApprovalStatus.APPROVED
            current.outcome = bet_resolution
            current.resolved_at = now
            apply_bet_resolve(bundle, approval=current, resolution=bet_resolution)
        elif current.kind in (ApprovalKind.SHIP, ApprovalKind.CUT):
            gate_resolution = assert_gate_resolution(_resolve_gate_resolution(resolution))
            if gate_resolution == GateResolution.APPROVE:
                current.status = ApprovalStatus.APPROVED
                current.outcome = gate_resolution
            else:
                current.status = ApprovalStatus.REJECTED
                current.outcome = gate_resolution
            current.resolved_at = now
            apply_ship_cut_resolve(bundle, approval=current, resolution=gate_resolution)
        else:
            gate_resolution = assert_gate_resolution(_resolve_gate_resolution(resolution))
            if gate_resolution == GateResolution.APPROVE:
                current.status = ApprovalStatus.APPROVED
                current.outcome = gate_resolution
            else:
                current.status = ApprovalStatus.REJECTED
                current.outcome = gate_resolution
            current.resolved_at = now
            apply_adr_resolve(bundle, approval=current, resolution=gate_resolution)

        sync_approval_to_bundle(bundle, current)
        record_resolve_gate(
            bundle,
            body=f"Resolved {current.kind.value} gate {approval_id} as {current.outcome}",
            payload={
                "approval_id": approval_id,
                "kind": current.kind.value,
                "outcome": current.outcome.value if current.outcome else None,
                "status": current.status.value,
                "actor": resolved_actor.value if resolved_actor else None,
            },
        )

    return integrity.run_durable_mutator(
        action="resolve_gate",
        expected_revision=expected_revision,
        mutate=mutate,
        actor=resolved_actor,
    )
