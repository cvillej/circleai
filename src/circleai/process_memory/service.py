"""Append-only decision log API (C04).

The decision log records process and control-plane events. It is **not** the ADR
registry. Required append points (SDLC § Decision log):

- ``propose_gate`` / ``resolve_gate`` — Approval propose/resolve
- ``arm_dispatch`` — human arming
- Fail-fast / replan: ``abandon_claim``, ``split_slice``, ``blocked``,
  ``unblock``, ``replan_bet``, ``reshape_active``
- ``gap_fill_backlog_change`` — gap-fill scheduling that changes the backlog
- ``pitch_reorder_next_bet`` — pitch reorder that changes next-bet target
- ``no_go_clarification`` — no-go clarifications
- ``reclaim`` — reclaim after lease expiry
- ``escape_hatch_repair`` — human escape-hatch tree repair

Appends mutate ``RepoPlanBundle.decisions`` in memory. Domain BCs (and
``PlanIntegrity`` mutators) must call these helpers inside a durable mutator
callback so entries land in the same SOR commit as the triggering transition.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.decision import DecisionEntry
from circleai.models.enums import DecisionEventType


class DecisionLogError(ValueError):
    """Raised when an append violates decision log invariants."""


def append(
    bundle: RepoPlanBundle,
    *,
    event_type: DecisionEventType | str,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    """Append a decision log entry to the in-memory bundle (append-only)."""
    resolved_type = _resolve_event_type(event_type)
    resolved_id = entry_id or uuid.uuid4().hex[:12]
    if resolved_id in bundle.decisions:
        raise DecisionLogError(f"decision log entry id already exists: {resolved_id}")

    timestamp = at or datetime.now(tz=UTC)
    entry = DecisionEntry(
        id=resolved_id,
        event_type=resolved_type.value,
        at=timestamp,
        body=body,
        payload=payload or {},
    )
    bundle.decisions[resolved_id] = entry
    return entry


def _resolve_event_type(event_type: DecisionEventType | str) -> DecisionEventType:
    if isinstance(event_type, DecisionEventType):
        return event_type
    try:
        return DecisionEventType(event_type)
    except ValueError as exc:
        known = ", ".join(member.value for member in DecisionEventType)
        raise DecisionLogError(
            f"unknown decision event type: {event_type!r}; expected one of: {known}"
        ) from exc


def _record(
    bundle: RepoPlanBundle,
    event_type: DecisionEventType,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return append(
        bundle,
        event_type=event_type,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_propose_gate(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.PROPOSE_GATE,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_resolve_gate(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.RESOLVE_GATE,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_arm_dispatch(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.ARM_DISPATCH,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_abandon_claim(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.ABANDON_CLAIM,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_split_slice(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.SPLIT_SLICE,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_blocked(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.BLOCKED,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_unblock(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.UNBLOCK,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_replan_bet(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.REPLAN_BET,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_reshape_active(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.RESHAPE_ACTIVE,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_gap_fill_backlog_change(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.GAP_FILL_BACKLOG_CHANGE,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_pitch_reorder_next_bet(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.PITCH_REORDER_NEXT_BET,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_no_go_clarification(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.NO_GO_CLARIFICATION,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_reclaim(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.RECLAIM,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


def record_escape_hatch_repair(
    bundle: RepoPlanBundle,
    *,
    body: str = "",
    payload: dict[str, Any] | None = None,
    entry_id: str | None = None,
    at: datetime | None = None,
) -> DecisionEntry:
    return _record(
        bundle,
        DecisionEventType.ESCAPE_HATCH_REPAIR,
        body=body,
        payload=payload,
        entry_id=entry_id,
        at=at,
    )


RECORD_BY_EVENT_TYPE: dict[DecisionEventType, Any] = {
    DecisionEventType.PROPOSE_GATE: record_propose_gate,
    DecisionEventType.RESOLVE_GATE: record_resolve_gate,
    DecisionEventType.ARM_DISPATCH: record_arm_dispatch,
    DecisionEventType.ABANDON_CLAIM: record_abandon_claim,
    DecisionEventType.SPLIT_SLICE: record_split_slice,
    DecisionEventType.BLOCKED: record_blocked,
    DecisionEventType.UNBLOCK: record_unblock,
    DecisionEventType.REPLAN_BET: record_replan_bet,
    DecisionEventType.RESHAPE_ACTIVE: record_reshape_active,
    DecisionEventType.GAP_FILL_BACKLOG_CHANGE: record_gap_fill_backlog_change,
    DecisionEventType.PITCH_REORDER_NEXT_BET: record_pitch_reorder_next_bet,
    DecisionEventType.NO_GO_CLARIFICATION: record_no_go_clarification,
    DecisionEventType.RECLAIM: record_reclaim,
    DecisionEventType.ESCAPE_HATCH_REPAIR: record_escape_hatch_repair,
}
