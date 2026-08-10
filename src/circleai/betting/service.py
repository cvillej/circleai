"""Betting service — pitch queue and pitch machine (C05)."""

from __future__ import annotations

from pydantic import BaseModel

from circleai.betting.eligibility import head_eligible_shaped_pitch_id
from circleai.betting.errors import BettingGuardError
from circleai.betting.guards import (
    assert_dispatch_idle_no_bet,
    is_no_go_widen,
    reject_non_intent_mark_shaped,
    reject_replan_non_active,
    reject_silent_abandon,
    validate_patch_field,
    validate_shaped_fields,
)
from circleai.betting.sync import (
    assert_at_most_one_active,
    insert_pitch_at_position,
    rewrite_pitch_queue,
    sync_pitch_to_bundle,
)
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.enums import Actor, DispatchState, PitchState, RejectionCode
from circleai.models.envelopes import RejectionEnvelope, SuccessEnvelope
from circleai.models.plan import Pitch, Plan
from circleai.plan_integrity import PlanIntegrity
from circleai.execution.leftovers import supersede_unfinished_slices
from circleai.process_memory import record_pitch_reorder_next_bet, record_replan_bet


class PitchFields(BaseModel):
    """Optional narrative and dependency fields for pitch create/update."""

    problem: str | None = None
    approach: str | None = None
    rabbit_holes: str | None = None
    no_gos: str | None = None
    done_when: str | None = None
    deps: list[str] | None = None


def _reject_guard(
    integrity: PlanIntegrity,
    message: str,
    *,
    actor: Actor | None = None,
) -> RejectionEnvelope:
    bundle = integrity._load_bundle()
    return RejectionEnvelope(
        code=RejectionCode.GUARD_FAILED,
        message=message,
        actor=actor,
        revision=bundle.manifest.revision,
        dirty=bundle.plan.dirty,
        dirty_reason=bundle.plan.dirty_reason,
    )


def _apply_field_updates(pitch: Pitch, fields: PitchFields) -> None:
    for name in ("problem", "approach", "rabbit_holes", "no_gos", "done_when"):
        value = getattr(fields, name)
        if value is not None:
            setattr(pitch, name, value)
    if fields.deps is not None:
        pitch.deps = list(fields.deps)


def pitch_upsert(
    integrity: PlanIntegrity,
    *,
    pitch_id: str,
    queue_position: int | None = None,
    fields: PitchFields | None = None,
    actor: Actor | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Create or update an intent/shaped pitch (soft draft)."""
    bundle = integrity._load_bundle()
    fields = fields or PitchFields()
    existing = bundle.plan.pitches.get(pitch_id)

    if existing is None:
        if queue_position is None:
            return _reject_guard(
                integrity,
                "queue_position is required when creating a pitch",
                actor=actor,
            )
    else:
        if existing.state not in (PitchState.INTENT, PitchState.SHAPED):
            return _reject_guard(
                integrity,
                f"pitch_upsert only allowed for intent or shaped; got {existing.state.value}",
                actor=actor,
            )
        try:
            reject_silent_abandon(existing)
        except BettingGuardError as exc:
            return _reject_guard(integrity, str(exc), actor=actor)

    def mutate(bundle: RepoPlanBundle) -> None:
        if pitch_id in bundle.plan.pitches:
            pitch = bundle.plan.pitches[pitch_id]
            reject_silent_abandon(pitch)
            if pitch.state not in (PitchState.INTENT, PitchState.SHAPED):
                msg = f"pitch_upsert only allowed for intent or shaped; got {pitch.state.value}"
                raise BettingGuardError(msg)
            _apply_field_updates(pitch, fields)
            if queue_position is not None:
                insert_pitch_at_position(bundle, pitch_id, position=queue_position)
            sync_pitch_to_bundle(bundle, pitch_id, pitch)
        else:
            if queue_position is None:
                raise BettingGuardError("queue_position is required when creating a pitch")
            pitch = Pitch(state=PitchState.INTENT, queue_position=queue_position)
            _apply_field_updates(pitch, fields)
            sync_pitch_to_bundle(bundle, pitch_id, pitch)
            insert_pitch_at_position(bundle, pitch_id, position=queue_position)
        assert_at_most_one_active(bundle.plan)

    return integrity.apply_soft_draft(mutate, action="pitch_upsert", actor=actor)


def pitch_reorder(
    integrity: PlanIntegrity,
    *,
    ordered_ids: list[str],
    expected_revision: int | None = None,
    actor: Actor | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Rewrite pitch queue order; durable SOR when next-bet target changes."""
    bundle = integrity._load_bundle()
    plan = bundle.plan

    if set(ordered_ids) != set(plan.pitch_queue):
        return _reject_guard(
            integrity,
            "ordered_ids must be a permutation of the current pitch queue",
            actor=actor,
        )

    before = head_eligible_shaped_pitch_id(plan)
    next_bet_changes = _preview_next_bet_change(plan, ordered_ids, before)

    def mutate(bundle: RepoPlanBundle) -> None:
        rewrite_pitch_queue(bundle, ordered_ids)
        if next_bet_changes:
            after = head_eligible_shaped_pitch_id(bundle.plan)
            record_pitch_reorder_next_bet(
                bundle,
                body="Pitch reorder changed authorized next bet target",
                payload={
                    "before": before,
                    "after": after,
                    "ordered_ids": ordered_ids,
                },
            )

    if next_bet_changes:
        if expected_revision is None:
            return _reject_guard(
                integrity,
                "expected_revision is required when reorder changes next-bet target",
                actor=actor,
            )
        return integrity.run_durable_mutator(
            action="pitch_reorder",
            expected_revision=expected_revision,
            mutate=mutate,
            actor=actor,
        )

    return integrity.apply_soft_draft(mutate, action="pitch_reorder", actor=actor)


def _preview_next_bet_change(
    plan: Plan,
    ordered_ids: list[str],
    before: str | None,
) -> bool:
    preview = Plan.model_validate(plan.model_dump())
    preview.pitch_queue = list(ordered_ids)
    for position, pitch_id in enumerate(ordered_ids):
        if pitch_id in preview.pitches:
            preview.pitches[pitch_id].queue_position = position
    after = head_eligible_shaped_pitch_id(preview)
    return before != after


def pitch_mark_shaped(
    integrity: PlanIntegrity,
    *,
    pitch_id: str,
    expected_revision: int,
    actor: Actor | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Transition intent → shaped with durable SOR commit."""
    bundle = integrity._load_bundle()
    pitch = bundle.plan.pitches.get(pitch_id)
    if pitch is None:
        return _reject_guard(integrity, f"unknown pitch: {pitch_id}", actor=actor)

    try:
        reject_non_intent_mark_shaped(pitch)
        validate_shaped_fields(pitch)
        assert_dispatch_idle_no_bet(bundle.plan)
    except BettingGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=actor)

    def mutate(bundle: RepoPlanBundle) -> None:
        pitch = bundle.plan.pitches[pitch_id]
        reject_non_intent_mark_shaped(pitch)
        validate_shaped_fields(pitch)
        assert_dispatch_idle_no_bet(bundle.plan)
        pitch.state = PitchState.SHAPED
        sync_pitch_to_bundle(bundle, pitch_id, pitch)
        assert_at_most_one_active(bundle.plan)

    return integrity.run_durable_mutator(
        action="pitch_mark_shaped",
        expected_revision=expected_revision,
        mutate=mutate,
        actor=actor,
    )


def patch_pitch(
    integrity: PlanIntegrity,
    *,
    pitch_id: str,
    field: str,
    value: str,
    actor: Actor | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Patch one allowed field on an intent/shaped/active pitch (soft draft)."""
    bundle = integrity._load_bundle()
    pitch = bundle.plan.pitches.get(pitch_id)
    if pitch is None:
        return _reject_guard(integrity, f"unknown pitch: {pitch_id}", actor=actor)

    try:
        validate_patch_field(pitch, field=field, new_value=value)
    except BettingGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=actor)

    def mutate(bundle: RepoPlanBundle) -> None:
        pitch = bundle.plan.pitches[pitch_id]
        validate_patch_field(pitch, field=field, new_value=value)
        if field == "deps":
            pitch.deps = [part.strip() for part in value.split(",") if part.strip()]
        else:
            setattr(pitch, field, value)
        sync_pitch_to_bundle(bundle, pitch_id, pitch)

    return integrity.apply_soft_draft(mutate, action="patch_pitch", actor=actor)


class ReplanBetFields(BaseModel):
    """Fields patchable via ``replan_bet`` on an active pitch."""

    problem: str | None = None
    approach: str | None = None
    rabbit_holes: str | None = None
    no_gos: str | None = None
    done_when: str | None = None


def replan_bet(
    integrity: PlanIntegrity,
    *,
    pitch_id: str,
    expected_revision: int,
    fields: ReplanBetFields | None = None,
    actor: Actor | None = None,
) -> SuccessEnvelope | RejectionEnvelope:
    """Replan an active bet — patch envelope fields and disarm dispatch."""
    bundle = integrity._load_bundle()
    pitch = bundle.plan.pitches.get(pitch_id)
    if pitch is None:
        return _reject_guard(integrity, f"unknown pitch: {pitch_id}", actor=actor)

    fields = fields or ReplanBetFields()
    if not any(
        getattr(fields, name) is not None
        for name in ("problem", "approach", "rabbit_holes", "no_gos", "done_when")
    ):
        return _reject_guard(
            integrity,
            "replan_bet requires at least one field to patch",
            actor=actor,
        )

    try:
        reject_replan_non_active(pitch)
        _validate_replan_fields(pitch, fields)
    except BettingGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=actor)

    def mutate(bundle: RepoPlanBundle) -> None:
        pitch = bundle.plan.pitches[pitch_id]
        reject_replan_non_active(pitch)
        _validate_replan_fields(pitch, fields)
        _apply_replan_fields(pitch, fields)
        sync_pitch_to_bundle(bundle, pitch_id, pitch)
        bundle.plan.dispatch.state = DispatchState.AWAIT_DISPATCH
        bundle.plan.dispatch.armed_slice_id = None
        supersede_unfinished_slices(bundle.plan)
        if bundle.plan.session_claim is not None:
            bundle.plan.session_claim = None
        record_replan_bet(
            bundle,
            body=f"Replan bet for pitch {pitch_id}",
            payload={"pitch_id": pitch_id, "fields": fields.model_dump(exclude_none=True)},
        )
        assert_at_most_one_active(bundle.plan)

    return integrity.run_durable_mutator(
        action="replan_bet",
        expected_revision=expected_revision,
        mutate=mutate,
        actor=actor,
    )


def _validate_replan_fields(pitch: Pitch, fields: ReplanBetFields) -> None:
    if fields.no_gos is not None and is_no_go_widen(pitch.no_gos, fields.no_gos):
        msg = "widening no-gos during replan_bet requires consent"
        raise BettingGuardError(msg)


def _apply_replan_fields(pitch: Pitch, fields: ReplanBetFields) -> None:
    for name in ("problem", "approach", "rabbit_holes", "no_gos", "done_when"):
        value = getattr(fields, name)
        if value is not None:
            setattr(pitch, name, value)
