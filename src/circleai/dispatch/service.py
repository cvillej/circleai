"""Dispatch control machine — arm_dispatch, disarm, empty-backlog projection (C07)."""

from __future__ import annotations

from enum import StrEnum

from circleai.betting.sync import active_pitch_id
from circleai.dispatch.errors import DispatchGuardError
from circleai.dispatch.guards import (
    assert_active_pitch,
    assert_arm_human,
    assert_await_dispatch,
    assert_dispatch_armed,
    assert_no_blocking_approval,
    assert_no_claim,
    open_slices_in_backlog,
    resolve_arm_target,
)
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.enums import Actor, DispatchState, RejectionCode
from circleai.models.envelopes import RejectionEnvelope, SuccessEnvelope
from circleai.models.plan import Plan
from circleai.plan_integrity import PlanIntegrity
from circleai.process_memory import record_arm_dispatch


class EmptyBacklogJudgment(StrEnum):
    """Typed empty-backlog projection outcomes (SDLC judgment inputs)."""

    FILL_GAP = "fill_gap"
    READY_TO_SHIP = "ready_to_ship"
    NEEDS_REPLAN = "needs_replan"


_JUDGMENT_TO_STATE: dict[EmptyBacklogJudgment, DispatchState] = {
    EmptyBacklogJudgment.FILL_GAP: DispatchState.EMPTY_BACKLOG_FILL_GAP,
    EmptyBacklogJudgment.READY_TO_SHIP: DispatchState.EMPTY_BACKLOG_READY_TO_SHIP,
    EmptyBacklogJudgment.NEEDS_REPLAN: DispatchState.EMPTY_BACKLOG_NEEDS_REPLAN,
}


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


def project_empty_backlog(
    plan: Plan,
    *,
    judgment: EmptyBacklogJudgment | str,
) -> DispatchState:
    """Project exactly one empty-backlog Dispatch state when backlog has no open slices."""
    if active_pitch_id(plan) is None:
        msg = "empty backlog projection requires an active pitch"
        raise DispatchGuardError(msg)
    if open_slices_in_backlog(plan):
        msg = "backlog is not empty"
        raise DispatchGuardError(msg)

    resolved = (
        judgment
        if isinstance(judgment, EmptyBacklogJudgment)
        else EmptyBacklogJudgment(judgment)
    )
    state = _JUDGMENT_TO_STATE[resolved]
    plan.dispatch.state = state
    plan.dispatch.armed_slice_id = None
    return state


def after_complete_or_release(
    plan: Plan,
    *,
    empty_judgment: EmptyBacklogJudgment | str | None = None,
) -> None:
    """Clear arm and move Dispatch to await or a typed empty-backlog outcome.

    Never leaves Dispatch armed and never auto-arms. Used by Execution (C08) and
    tests to prove the complete/release path pacing rules.
    """
    plan.dispatch.armed_slice_id = None

    if active_pitch_id(plan) is None:
        plan.dispatch.state = DispatchState.IDLE_NO_BET
        return

    if not open_slices_in_backlog(plan):
        if empty_judgment is None:
            msg = "empty backlog requires empty_judgment"
            raise DispatchGuardError(msg)
        project_empty_backlog(plan, judgment=empty_judgment)
    else:
        plan.dispatch.state = DispatchState.AWAIT_DISPATCH


def arm_dispatch(
    integrity: PlanIntegrity,
    *,
    actor: Actor | str | None,
    expected_revision: int,
    slice_id: str | None = None,
    cancel: bool = False,
) -> SuccessEnvelope | RejectionEnvelope:
    """Arm or disarm dispatch for the next slice (human-only, durable SOR)."""
    resolved_actor = _resolve_actor(actor)

    if resolved_actor != Actor.HUMAN:
        return _reject_guard(
            integrity,
            "arm_dispatch requires actor=human",
            actor=resolved_actor,
            code=RejectionCode.ILLEGAL_ACTOR,
        )

    bundle = integrity._load_bundle()

    if cancel:
        try:
            assert_dispatch_armed(bundle.plan)
        except DispatchGuardError as exc:
            return _reject_guard(integrity, str(exc), actor=resolved_actor)

        def disarm_mutate(disarm_bundle: RepoPlanBundle) -> None:
            assert_arm_human(resolved_actor)
            assert_dispatch_armed(disarm_bundle.plan)
            disarm_bundle.plan.dispatch.state = DispatchState.AWAIT_DISPATCH
            disarm_bundle.plan.dispatch.armed_slice_id = None
            record_arm_dispatch(
                disarm_bundle,
                body="Disarmed dispatch",
                payload={"cancel": True},
            )

        return integrity.run_durable_mutator(
            action="arm_dispatch",
            expected_revision=expected_revision,
            mutate=disarm_mutate,
            actor=resolved_actor,
        )

    try:
        assert_await_dispatch(bundle.plan)
        assert_active_pitch(bundle.plan)
        assert_no_blocking_approval(bundle)
        assert_no_claim(bundle.plan)
        resolve_arm_target(bundle.plan, slice_id)
    except DispatchGuardError as exc:
        return _reject_guard(integrity, str(exc), actor=resolved_actor)

    def arm_mutate(arm_bundle: RepoPlanBundle) -> None:
        assert_arm_human(resolved_actor)
        assert_await_dispatch(arm_bundle.plan)
        assert_active_pitch(arm_bundle.plan)
        assert_no_blocking_approval(arm_bundle)
        assert_no_claim(arm_bundle.plan)
        target = resolve_arm_target(arm_bundle.plan, slice_id)
        arm_bundle.plan.dispatch.state = DispatchState.DISPATCH_ARMED
        arm_bundle.plan.dispatch.armed_slice_id = target
        record_arm_dispatch(
            arm_bundle,
            body=f"Armed slice {target}",
            payload={"slice_id": target},
        )

    return integrity.run_durable_mutator(
        action="arm_dispatch",
        expected_revision=expected_revision,
        mutate=arm_mutate,
        actor=resolved_actor,
    )
