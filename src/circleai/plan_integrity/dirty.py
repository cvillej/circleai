"""Dirty machine helpers for PlanIntegrity (SDLC Dirty machine)."""

from __future__ import annotations

from circleai.models.enums import DirtyReason, DirtyState, WorkOrderAction
from circleai.models.plan import Plan
from circleai.models.work_order import WorkOrder


def transitions_blocked(plan: Plan, *, is_retry: bool = False) -> bool:
    """Return True when durable transitions must be rejected."""
    if plan.dirty == DirtyState.CONFLICT:
        return True
    if plan.dirty == DirtyState.TRANSITION_PENDING and not is_retry:
        return True
    return False


def work_order_action_for_dirty_reason(reason: DirtyReason | None) -> WorkOrderAction:
    """Map ``dirty_reason`` to the recovery WorkOrder action (priority 1)."""
    if reason == DirtyReason.STALE_REVISION:
        return WorkOrderAction.ORIENT_RELOAD
    if reason == DirtyReason.MERGE_CONFLICT:
        return WorkOrderAction.FIX_TREE
    if reason == DirtyReason.TRANSITION_FAILED:
        return WorkOrderAction.RETRY_TRANSITION
    if reason == DirtyReason.APPLY_FAILED:
        return WorkOrderAction.ORIENT_RELOAD
    return WorkOrderAction.IDLE


def stub_work_order(*, revision: int, plan: Plan) -> WorkOrder:
    """Minimal WorkOrder for Dirty recovery (C03 stub; full priority in C10)."""
    action = work_order_action_for_dirty_reason(plan.dirty_reason)
    recovery: list[str] | None = None
    if plan.recovery is not None:
        steps = plan.recovery.get("steps")
        if isinstance(steps, list):
            recovery = [str(step) for step in steps]
    return WorkOrder(
        revision=revision,
        dirty=plan.dirty,
        dirty_reason=plan.dirty_reason,
        action=action,
        rationale=f"Dirty recovery: {plan.dirty_reason or plan.dirty.value}",
        recovery=recovery,
    )
