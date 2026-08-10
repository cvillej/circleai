"""Execution service — slice backlog, SessionClaim, start/complete/fail_fast (C08)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from enum import StrEnum

from pydantic import BaseModel, Field

from circleai.config import get_settings
from circleai.consent.bundle_sync import sync_approval_to_bundle
from circleai.dispatch import EmptyBacklogJudgment, after_complete_or_release
from circleai.dispatch.guards import assert_start_requires_arm
from circleai.execution.errors import EvidenceError, ExecutionGuardError
from circleai.execution.evidence import suggested_trailer, verify_slice_evidence
from circleai.execution.guards import (
    assert_active_pitch_for_session,
    assert_at_most_one_claimed,
    assert_holder_or_expired,
    assert_no_blocking_approval,
    assert_pitch_shaped_or_active,
    assert_slice_state,
    can_start_slice,
    claim_is_expired,
)
from circleai.execution.leftovers import (
    apply_backlog_order,
    supersede_unfinished_slices,
)
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.approval import Approval
from circleai.models.enums import (
    Actor,
    ApprovalKind,
    ApprovalStatus,
    DispatchState,
    FailFastSubtype,
    RejectionCode,
    SliceState,
)
from circleai.models.envelopes import RejectionEnvelope, SuccessEnvelope
from circleai.models.plan import SessionClaim, SliceRecord
from circleai.plan_integrity import PlanIntegrity
from circleai.process_memory import (
    record_abandon_claim,
    record_blocked,
    record_gap_fill_backlog_change,
    record_propose_gate,
    record_reclaim,
    record_replan_bet,
    record_reshape_active,
    record_split_slice,
    record_unblock,
)


class AbandonOutcome(StrEnum):
    """Outcome for fail_fast(abandon_claim)."""

    OPEN = "open"
    ABANDONED = "abandoned"


class SliceDef(BaseModel):
    """Definition for creating or updating an open slice."""

    title: str
    done_when: str = ""
    path_hints: list[str] = Field(default_factory=list)


class SplitChild(BaseModel):
    """Child slice created by fail_fast(split_slice)."""

    slice_id: str
    title: str
    done_when: str = ""


def _resolve_actor(actor: Actor | str | None) -> Actor | None:
    if actor is None:
        return None
    if isinstance(actor, Actor):
        return actor
    return Actor(actor)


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


def _success(bundle: RepoPlanBundle) -> SuccessEnvelope:
    return SuccessEnvelope(
        revision=bundle.manifest.revision,
        dirty=bundle.plan.dirty,
        dirty_reason=bundle.plan.dirty_reason,
    )


def _resolve_empty_judgment(
    plan,
    empty_judgment: EmptyBacklogJudgment | str | None,
) -> EmptyBacklogJudgment | None:
    """Default empty-backlog judgment when backlog has no open slices after transition."""
    from circleai.dispatch.guards import open_slices_in_backlog

    if open_slices_in_backlog(plan):
        return empty_judgment
    if empty_judgment is not None:
        return empty_judgment
    return EmptyBacklogJudgment.READY_TO_SHIP


def _clear_session_claim(plan) -> None:
    plan.session_claim = None


def _release_claim_fields(record: SliceRecord) -> None:
    record.holder = None
    record.claimed_at = None


def backlog_upsert(
    integrity: PlanIntegrity,
    *,
    slices: dict[str, SliceDef],
    backlog_order: list[str],
    gap_fill: bool = False,
    expected_revision: int | None = None,
    actor: Actor | str | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Create or reorder open slices with explicit backlog order."""
    resolved_actor = _resolve_actor(actor)
    bundle = integrity._load_bundle()

    try:
        assert_pitch_shaped_or_active(bundle.plan)
        if set(backlog_order) != set(slices.keys()):
            msg = "backlog_order must list exactly the slice ids being upserted"
            raise ExecutionGuardError(msg)
    except ExecutionGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=resolved_actor)

    def mutate(upsert_bundle: RepoPlanBundle) -> None:
        assert_pitch_shaped_or_active(upsert_bundle.plan)
        for slice_id, definition in slices.items():
            existing = upsert_bundle.plan.slices.get(slice_id)
            if existing is None:
                upsert_bundle.plan.slices[slice_id] = SliceRecord(
                    state=SliceState.OPEN,
                    title=definition.title,
                    done_when=definition.done_when,
                    path_hints=list(definition.path_hints),
                )
            else:
                if existing.state != SliceState.OPEN:
                    msg = (
                        f"backlog_upsert can only update open slices; "
                        f"{slice_id} is {existing.state.value}"
                    )
                    raise ExecutionGuardError(msg)
                existing.title = definition.title
                existing.done_when = definition.done_when
                existing.path_hints = list(definition.path_hints)

        apply_backlog_order(upsert_bundle.plan, backlog_order)

        if gap_fill:
            upsert_bundle.plan.dispatch.state = DispatchState.AWAIT_DISPATCH
            upsert_bundle.plan.dispatch.armed_slice_id = None
            record_gap_fill_backlog_change(
                upsert_bundle,
                body="Gap-fill backlog change accepted",
                payload={"backlog_order": backlog_order},
            )

    if gap_fill:
        if expected_revision is None:
            return _reject_guard(
                integrity,
                "expected_revision is required for gap_fill backlog_upsert",
                actor=resolved_actor,
            )
        return integrity.run_durable_mutator(
            action="backlog_upsert",
            expected_revision=expected_revision,
            mutate=mutate,
            actor=resolved_actor,
        )

    return integrity.apply_soft_draft(mutate, action="backlog_upsert", actor=resolved_actor)


def start_slice(
    integrity: PlanIntegrity,
    *,
    slice_id: str,
    session_id: str,
    expected_revision: int,
    actor: Actor | str | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Claim a slice — requires arm or expired reclaim."""
    resolved_actor = _resolve_actor(actor)
    bundle = integrity._load_bundle()

    try:
        assert_active_pitch_for_session(bundle.plan)
        assert_no_blocking_approval(bundle)
        mode = can_start_slice(
            bundle.plan,
            slice_id=slice_id,
            session_id=session_id,
        )
    except ExecutionGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=resolved_actor)

    settings = get_settings()
    now = datetime.now(tz=UTC)
    ttl = timedelta(seconds=settings.lease_ttl_seconds)

    def mutate(start_bundle: RepoPlanBundle) -> None:
        assert_active_pitch_for_session(start_bundle.plan)
        assert_no_blocking_approval(start_bundle)
        start_mode = can_start_slice(
            start_bundle.plan,
            slice_id=slice_id,
            session_id=session_id,
            now=now,
        )
        record = start_bundle.plan.slices[slice_id]
        expires_at = now + ttl

        if start_mode == "reclaim":
            record.holder = session_id
            record.claimed_at = now
            start_bundle.plan.session_claim = SessionClaim(
                slice_id=slice_id,
                holder=session_id,
                claimed_at=now,
                expires_at=expires_at,
            )
            start_bundle.plan.dispatch.state = DispatchState.SESSION_ACTIVE
            start_bundle.plan.dispatch.armed_slice_id = None
            record_reclaim(
                start_bundle,
                body=f"Reclaimed expired lease for slice {slice_id}",
                payload={"slice_id": slice_id, "holder": session_id},
            )
            return

        assert_start_requires_arm(start_bundle.plan, slice_id)
        assert_slice_state(record, SliceState.OPEN, slice_id=slice_id)

        record.state = SliceState.CLAIMED
        record.holder = session_id
        record.claimed_at = now
        start_bundle.plan.session_claim = SessionClaim(
            slice_id=slice_id,
            holder=session_id,
            claimed_at=now,
            expires_at=expires_at,
        )
        start_bundle.plan.dispatch.state = DispatchState.SESSION_ACTIVE
        start_bundle.plan.dispatch.armed_slice_id = None
        assert_at_most_one_claimed(start_bundle.plan)

    result = integrity.run_durable_mutator(
        action="start_slice",
        expected_revision=expected_revision,
        mutate=mutate,
        actor=resolved_actor,
    )
    if result.ok and mode == "armed":
        _ = suggested_trailer(slice_id)
    return result


def _try_idempotent_complete(
    integrity: PlanIntegrity,
    *,
    slice_id: str,
) -> SuccessEnvelope | None:
    """Return success envelope when complete_slice already applied."""
    bundle = integrity._load_bundle()
    record = bundle.plan.slices.get(slice_id)
    if record is None or record.state != SliceState.DONE:
        return None
    if record.evidence_sha:
        return _success(bundle)
    if record.claimed_at is None:
        return None
    try:
        evidence = verify_slice_evidence(
            integrity._adapter.root,
            slice_id=slice_id,
            claimed_at=record.claimed_at,
        )
    except EvidenceError:
        return None
    if record.evidence_sha != evidence.evidence_sha:
        return None
    return _success(bundle)


def complete_slice(
    integrity: PlanIntegrity,
    *,
    slice_id: str,
    session_id: str,
    expected_revision: int,
    head_sha: str | None = None,
    empty_judgment: EmptyBacklogJudgment | str | None = None,
    actor: Actor | str | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Mark slice done after Policy A product trailer evidence."""
    resolved_actor = _resolve_actor(actor)
    bundle = integrity._load_bundle()

    idempotent = _try_idempotent_complete(integrity, slice_id=slice_id)
    if idempotent is not None:
        return idempotent

    record = bundle.plan.slices.get(slice_id)
    if record is None:
        return _reject_guard(integrity, f"unknown slice: {slice_id}", actor=resolved_actor)

    if bundle.manifest.revision != expected_revision:
        idempotent = _try_idempotent_complete(integrity, slice_id=slice_id)
        if idempotent is not None:
            return idempotent
        return integrity._reject_stale_revision(bundle, expected_revision, actor=resolved_actor)

    try:
        assert_slice_state(record, SliceState.CLAIMED, slice_id=slice_id)
        assert_holder_or_expired(
            bundle.plan,
            slice_id=slice_id,
            session_id=session_id,
        )
        if record.claimed_at is None:
            msg = "claimed slice missing claimed_at"
            raise ExecutionGuardError(msg)
        evidence = verify_slice_evidence(
            integrity._adapter.root,
            slice_id=slice_id,
            claimed_at=record.claimed_at,
            head_sha=head_sha,
        )
    except (ExecutionGuardError, EvidenceError) as exc:
        return _reject_guard(integrity, str(exc), actor=resolved_actor)

    def mutate(complete_bundle: RepoPlanBundle) -> None:
        rec = complete_bundle.plan.slices[slice_id]
        assert_slice_state(rec, SliceState.CLAIMED, slice_id=slice_id)
        assert_holder_or_expired(
            complete_bundle.plan,
            slice_id=slice_id,
            session_id=session_id,
        )
        if rec.claimed_at is None:
            raise ExecutionGuardError("claimed slice missing claimed_at")
        ev = verify_slice_evidence(
            integrity._adapter.root,
            slice_id=slice_id,
            claimed_at=rec.claimed_at,
            head_sha=head_sha,
        )
        rec.state = SliceState.DONE
        rec.evidence_sha = ev.evidence_sha
        _release_claim_fields(rec)
        _clear_session_claim(complete_bundle.plan)
        after_complete_or_release(
            complete_bundle.plan,
            empty_judgment=_resolve_empty_judgment(
                complete_bundle.plan,
                empty_judgment,
            ),
        )
        assert_at_most_one_claimed(complete_bundle.plan)

    return integrity.run_durable_mutator(
        action="complete_slice",
        expected_revision=expected_revision,
        mutate=mutate,
        actor=resolved_actor,
    )


def fail_fast(
    integrity: PlanIntegrity,
    *,
    slice_id: str,
    subtype: FailFastSubtype | str,
    expected_revision: int,
    session_id: str | None = None,
    abandon_outcome: AbandonOutcome | str = AbandonOutcome.OPEN,
    blocked_reason: str | None = None,
    split_children: list[SplitChild] | None = None,
    split_backlog_order: list[str] | None = None,
    replan_backlog_order: list[str] | None = None,
    replan_slices: dict[str, SliceDef] | None = None,
    reshape_gate_kind: ApprovalKind = ApprovalKind.CUT,
    approval_id: str | None = None,
    empty_judgment: EmptyBacklogJudgment | str | None = None,
    actor: Actor | str | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Execute a fail_fast subtype recovery transition."""
    resolved_actor = _resolve_actor(actor)
    resolved_subtype = (
        subtype if isinstance(subtype, FailFastSubtype) else FailFastSubtype(subtype)
    )
    resolved_abandon = (
        abandon_outcome
        if isinstance(abandon_outcome, AbandonOutcome)
        else AbandonOutcome(abandon_outcome)
    )

    bundle = integrity._load_bundle()
    record = bundle.plan.slices.get(slice_id)
    if record is None and resolved_subtype != FailFastSubtype.RESHAPE_ACTIVE:
        return _reject_guard(integrity, f"unknown slice: {slice_id}", actor=resolved_actor)

    if resolved_subtype in (
        FailFastSubtype.ABANDON_CLAIM,
        FailFastSubtype.SPLIT_SLICE,
        FailFastSubtype.BLOCKED,
    ):
        if session_id is None:
            return _reject_guard(
                integrity,
                "session_id is required for this fail_fast subtype",
                actor=resolved_actor,
            )
        try:
            assert_holder_or_expired(
                bundle.plan,
                slice_id=slice_id,
                session_id=session_id,
            )
        except ExecutionGuardError as exc:
            return _reject_guard(integrity, str(exc), actor=resolved_actor)

    def mutate(fail_bundle: RepoPlanBundle) -> None:
        if resolved_subtype == FailFastSubtype.ABANDON_CLAIM:
            _fail_abandon_claim(
                fail_bundle,
                slice_id=slice_id,
                outcome=resolved_abandon,
                empty_judgment=empty_judgment,
            )
        elif resolved_subtype == FailFastSubtype.SPLIT_SLICE:
            _fail_split_slice(
                fail_bundle,
                slice_id=slice_id,
                children=split_children or [],
                backlog_order=split_backlog_order,
                empty_judgment=empty_judgment,
            )
        elif resolved_subtype == FailFastSubtype.BLOCKED:
            _fail_blocked(
                fail_bundle,
                slice_id=slice_id,
                reason=blocked_reason or "",
            )
        elif resolved_subtype == FailFastSubtype.REPLAN_BET:
            _fail_replan_bet(
                fail_bundle,
                replan_slices=replan_slices,
                replan_backlog_order=replan_backlog_order,
                empty_judgment=empty_judgment,
            )
        elif resolved_subtype == FailFastSubtype.RESHAPE_ACTIVE:
            _fail_reshape_active(
                fail_bundle,
                slice_id=slice_id,
                gate_kind=reshape_gate_kind,
                approval_id=approval_id,
                empty_judgment=empty_judgment,
            )
        else:
            msg = f"unsupported fail_fast subtype: {resolved_subtype.value}"
            raise ExecutionGuardError(msg)

    return integrity.run_durable_mutator(
        action="fail_fast",
        expected_revision=expected_revision,
        mutate=mutate,
        actor=resolved_actor,
    )


def _fail_abandon_claim(
    bundle: RepoPlanBundle,
    *,
    slice_id: str,
    outcome: AbandonOutcome,
    empty_judgment: EmptyBacklogJudgment | str | None,
) -> None:
    record = bundle.plan.slices[slice_id]
    assert_slice_state(record, SliceState.CLAIMED, slice_id=slice_id)
    if outcome == AbandonOutcome.OPEN:
        record.state = SliceState.OPEN
    else:
        record.state = SliceState.ABANDONED
    _release_claim_fields(record)
    _clear_session_claim(bundle.plan)
    record_abandon_claim(
        bundle,
        body=f"Abandoned claim on slice {slice_id} → {outcome.value}",
        payload={"slice_id": slice_id, "outcome": outcome.value},
    )
    after_complete_or_release(
        bundle.plan,
        empty_judgment=_resolve_empty_judgment(bundle.plan, empty_judgment),
    )


def _fail_split_slice(
    bundle: RepoPlanBundle,
    *,
    slice_id: str,
    children: list[SplitChild],
    backlog_order: list[str] | None,
    empty_judgment: EmptyBacklogJudgment | str | None,
) -> None:
    record = bundle.plan.slices[slice_id]
    assert_slice_state(
        record,
        SliceState.OPEN,
        SliceState.CLAIMED,
        slice_id=slice_id,
    )
    if not children:
        msg = "split_slice requires at least one child slice"
        raise ExecutionGuardError(msg)

    was_claimed = record.state == SliceState.CLAIMED
    record.state = SliceState.SUPERSEDED
    _release_claim_fields(record)
    if was_claimed:
        _clear_session_claim(bundle.plan)

    new_order = backlog_order or [child.slice_id for child in children]
    child_ids = {child.slice_id for child in children}
    if set(new_order) != child_ids:
        msg = "split_backlog_order must list exactly the new child slice ids"
        raise ExecutionGuardError(msg)

    for child in children:
        bundle.plan.slices[child.slice_id] = SliceRecord(
            state=SliceState.OPEN,
            title=child.title,
            done_when=child.done_when,
        )

    old_order = [sid for sid in bundle.plan.backlog_order if sid != slice_id]
    insert_at = 0
    for index, sid in enumerate(bundle.plan.backlog_order):
        if sid == slice_id:
            insert_at = index
            break
    for index, child_id in enumerate(new_order):
        old_order.insert(insert_at + index, child_id)

    apply_backlog_order(bundle.plan, old_order)
    record_split_slice(
        bundle,
        body=f"Split slice {slice_id} into {new_order}",
        payload={"parent": slice_id, "children": new_order},
    )
    after_complete_or_release(
        bundle.plan,
        empty_judgment=_resolve_empty_judgment(bundle.plan, empty_judgment),
    )


def _fail_blocked(
    bundle: RepoPlanBundle,
    *,
    slice_id: str,
    reason: str,
) -> None:
    record = bundle.plan.slices[slice_id]
    assert_slice_state(record, SliceState.CLAIMED, slice_id=slice_id)
    if not reason.strip():
        msg = "blocked fail_fast requires blocked_reason"
        raise ExecutionGuardError(msg)
    record.state = SliceState.BLOCKED
    record.blocked_reason = reason.strip()
    _release_claim_fields(record)
    _clear_session_claim(bundle.plan)
    bundle.plan.dispatch.state = DispatchState.AWAIT_DISPATCH
    bundle.plan.dispatch.armed_slice_id = None
    record_blocked(
        bundle,
        body=f"Slice {slice_id} blocked: {reason}",
        payload={"slice_id": slice_id, "reason": reason},
    )


def _fail_replan_bet(
    bundle: RepoPlanBundle,
    *,
    replan_slices: dict[str, SliceDef] | None,
    replan_backlog_order: list[str] | None,
    empty_judgment: EmptyBacklogJudgment | str | None,
) -> None:
    supersede_unfinished_slices(bundle.plan)
    _clear_session_claim(bundle.plan)
    bundle.plan.dispatch.state = DispatchState.AWAIT_DISPATCH
    bundle.plan.dispatch.armed_slice_id = None

    if replan_slices and replan_backlog_order:
        for slice_id, definition in replan_slices.items():
            bundle.plan.slices[slice_id] = SliceRecord(
                state=SliceState.OPEN,
                title=definition.title,
                done_when=definition.done_when,
                path_hints=list(definition.path_hints),
            )
        apply_backlog_order(bundle.plan, replan_backlog_order)
    elif not open_slices_remain(bundle.plan):
        after_complete_or_release(
            bundle.plan,
            empty_judgment=_resolve_empty_judgment(bundle.plan, empty_judgment),
        )
        record_replan_bet(
            bundle,
            body="Replan bet superseded unfinished slices",
            payload={"backlog_order": bundle.plan.backlog_order},
        )
        return

    record_replan_bet(
        bundle,
        body="Replan bet superseded unfinished slices",
        payload={"backlog_order": bundle.plan.backlog_order},
    )


def _fail_reshape_active(
    bundle: RepoPlanBundle,
    *,
    slice_id: str,
    gate_kind: ApprovalKind,
    approval_id: str | None,
    empty_judgment: EmptyBacklogJudgment | str | None,
) -> None:
    from circleai.betting.sync import active_pitch_id

    pitch_id = active_pitch_id(bundle.plan)
    if pitch_id is None:
        msg = "reshape_active requires an active pitch"
        raise ExecutionGuardError(msg)

    claim = bundle.plan.session_claim
    if claim is not None:
        if slice_id and claim.slice_id == slice_id:
            record = bundle.plan.slices.get(slice_id)
            if record is not None and record.state == SliceState.CLAIMED:
                record.state = SliceState.OPEN
                _release_claim_fields(record)
        _clear_session_claim(bundle.plan)

    bundle.plan.dispatch.state = DispatchState.AWAIT_DISPATCH
    bundle.plan.dispatch.armed_slice_id = None

    if gate_kind not in (ApprovalKind.CUT, ApprovalKind.SHIP):
        msg = "reshape_active gate_kind must be cut or ship"
        raise ExecutionGuardError(msg)

    new_approval_id = approval_id or uuid.uuid4().hex[:12]
    if new_approval_id in bundle.approvals:
        msg = f"approval id already exists: {new_approval_id}"
        raise ExecutionGuardError(msg)

    now = datetime.now(tz=UTC)
    approval = Approval(
        id=new_approval_id,
        kind=gate_kind,
        status=ApprovalStatus.PENDING,
        target_pitch_id=pitch_id,
        proposed_at=now,
    )
    sync_approval_to_bundle(bundle, approval)
    record_propose_gate(
        bundle,
        body=f"reshape_active proposed {gate_kind.value} gate {new_approval_id}",
        payload={
            "approval_id": new_approval_id,
            "kind": gate_kind.value,
            "target_pitch_id": pitch_id,
            "via": "reshape_active",
        },
    )
    record_reshape_active(
        bundle,
        body=f"reshape_active for pitch {pitch_id}",
        payload={"pitch_id": pitch_id, "approval_id": new_approval_id},
    )


def open_slices_remain(plan) -> bool:
    """Return True when backlog has open slices."""
    from circleai.dispatch.guards import open_slices_in_backlog

    return bool(open_slices_in_backlog(plan))


def unblock(
    integrity: PlanIntegrity,
    *,
    slice_id: str,
    expected_revision: int,
    actor: Actor | str | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Transition blocked slice back to open."""
    resolved_actor = _resolve_actor(actor)
    bundle = integrity._load_bundle()
    record = bundle.plan.slices.get(slice_id)
    if record is None:
        return _reject_guard(integrity, f"unknown slice: {slice_id}", actor=resolved_actor)

    try:
        assert_slice_state(record, SliceState.BLOCKED, slice_id=slice_id)
    except ExecutionGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=resolved_actor)

    def mutate(unblock_bundle: RepoPlanBundle) -> None:
        rec = unblock_bundle.plan.slices[slice_id]
        assert_slice_state(rec, SliceState.BLOCKED, slice_id=slice_id)
        rec.state = SliceState.OPEN
        rec.blocked_reason = None
        record_unblock(
            unblock_bundle,
            body=f"Unblocked slice {slice_id}",
            payload={"slice_id": slice_id},
        )

    return integrity.run_durable_mutator(
        action="unblock",
        expected_revision=expected_revision,
        mutate=mutate,
        actor=resolved_actor,
    )
