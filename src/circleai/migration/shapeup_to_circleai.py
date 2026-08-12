"""Transform Shape Up snapshot into CircleAI RepoPlanBundle."""

from __future__ import annotations

from datetime import UTC, datetime

from circleai.betting.sync import sync_pitch_to_bundle
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.migration.shapeup_dump import ShapeUpBet, ShapeUpPitch, ShapeUpSnapshot
from circleai.models.decision import DecisionEntry
from circleai.models.enums import (
    DecisionEventType,
    DirtyState,
    DispatchState,
    PitchState,
    SliceState,
)
from circleai.models.factory import empty_repo_plan
from circleai.models.plan import BetMetadata, DispatchControl, Pitch, SliceRecord

_DROP_EXTERNAL_IDS = frozenset({"PT-activate"})

_SHIPPED_ORDER = [
    "P0",
    "P1",
    "P2",
    "P3",
    "P4",
    "P5",
    "P6",
    "P7",
    "P8",
    "P9",
    "P10",
    "P11",
    "P12",
    "P13",
    "P14",
    "P15",
    "P16",
    "P17",
    "P18",
    "P19",
    "P20",
    "H2-dual-store",
]

_QUEUE_HEAD = ["P21", "P22", "P23", "H3-vision"]

_SCOPE_STATUS_TO_SLICE: dict[str, SliceState] = {
    "UNSTARTED": SliceState.OPEN,
    "UPHILL": SliceState.OPEN,
    "DOWNHILL": SliceState.OPEN,
    "DONE": SliceState.DONE,
    "CUT": SliceState.CUT,
}


def _latest_bet(snapshot: ShapeUpSnapshot, pitch_id: int) -> ShapeUpBet | None:
    bets = snapshot.bets_by_pitch.get(pitch_id, [])
    if not bets:
        return None
    return max(bets, key=lambda b: (b.decided_at, b.id))


def _pitch_state(pitch: ShapeUpPitch, bet: ShapeUpBet | None) -> PitchState:
    if pitch.status == "KILLED":
        return PitchState.CUT
    if pitch.status == "DONE":
        return PitchState.SHIPPED
    if pitch.status == "BET" and bet is not None:
        if bet.circuit_breaker == "IN_PROGRESS":
            return PitchState.ACTIVE
        if bet.circuit_breaker in {"SHIPPED", "CUT_SCOPE"}:
            return PitchState.SHIPPED
        if bet.circuit_breaker == "STOPPED":
            return PitchState.SHAPED
    if pitch.status == "SHAPED":
        return PitchState.SHAPED
    if pitch.status == "RAW":
        return PitchState.INTENT
    return PitchState.SHAPED


def _bet_metadata(state: PitchState, bet: ShapeUpBet | None) -> BetMetadata | None:
    if bet is None:
        return None
    if state == PitchState.ACTIVE:
        return BetMetadata(approved_at=bet.decided_at)
    if state == PitchState.SHIPPED:
        return BetMetadata(approved_at=bet.decided_at, closed_at=bet.decided_at)
    return None


def _build_pitch_queue(snapshot: ShapeUpSnapshot) -> list[str]:
    """Ordered pitch ids for migration."""
    present = {
        ext: ext
        for ext in snapshot.pitch_id_by_external
        if ext not in _DROP_EXTERNAL_IDS
    }
    queue: list[str] = []
    for ext in _QUEUE_HEAD:
        if ext in present:
            queue.append(ext)
    for ext in _SHIPPED_ORDER:
        if ext in present and ext not in queue:
            queue.append(ext)
    if "H3-barium" in present and "H3-barium" not in queue:
        queue.append("H3-barium")
    return queue


def _scope_to_slice(scope_id: int, scope, *, backlog_position: int | None) -> tuple[str, SliceRecord]:
    slice_id = str(scope_id)
    title = scope.name
    done_when = (scope.description or "").strip()
    state = _SCOPE_STATUS_TO_SLICE.get(scope.status, SliceState.OPEN)
    return slice_id, SliceRecord(
        state=state,
        title=title,
        done_when=done_when,
        backlog_position=backlog_position,
    )


def _add_slices_for_bet(
    bundle: RepoPlanBundle,
    snapshot: ShapeUpSnapshot,
    bet: ShapeUpBet,
    *,
    include_in_backlog: bool,
) -> list[str]:
    """Add scope slices for a bet; return backlog order when include_in_backlog."""
    backlog: list[str] = []
    scopes = snapshot.scopes_by_bet.get(bet.id, [])
    for position, scope in enumerate(scopes):
        slice_id, record = _scope_to_slice(
            scope.id,
            scope,
            backlog_position=position if include_in_backlog else None,
        )
        bundle.plan.slices[slice_id] = record
        if include_in_backlog:
            backlog.append(slice_id)
    return backlog


def migrate_shapeup_snapshot(snapshot: ShapeUpSnapshot) -> RepoPlanBundle:
    """Build a CircleAI RepoPlanBundle from a parsed Shape Up snapshot."""
    manifest, plan = empty_repo_plan()
    bundle = RepoPlanBundle(manifest=manifest, plan=plan)

    pitch_queue = _build_pitch_queue(snapshot)
    active_external: str | None = None

    for position, external_id in enumerate(pitch_queue):
        pitch_row = snapshot.pitches.get(snapshot.pitch_id_by_external[external_id])
        if pitch_row is None:
            continue
        bet = _latest_bet(snapshot, pitch_row.id)
        state = _pitch_state(pitch_row, bet)
        if state == PitchState.ACTIVE:
            active_external = external_id

        deps = list(snapshot.pitch_deps.get(external_id, []))
        pitch = Pitch(
            state=state,
            queue_position=position,
            problem=pitch_row.problem,
            approach=pitch_row.solution_md or "",
            rabbit_holes=pitch_row.rabbit_holes_md or "",
            no_gos=pitch_row.no_gos_md or "",
            done_when=pitch_row.done_when_md or "",
            deps=deps,
            bet=_bet_metadata(state, bet),
        )
        sync_pitch_to_bundle(bundle, external_id, pitch)

        if bet is None:
            continue

        include_backlog = external_id == active_external
        if state in {PitchState.ACTIVE, PitchState.SHAPED}:
            backlog = _add_slices_for_bet(
                bundle,
                snapshot,
                bet,
                include_in_backlog=include_backlog,
            )
            if include_backlog:
                plan.backlog_order = backlog

    plan.pitch_queue = pitch_queue

    if active_external is not None:
        plan.dispatch = DispatchControl(
            state=DispatchState.AWAIT_DISPATCH,
            armed_slice_id=None,
        )
    else:
        plan.dispatch = DispatchControl(
            state=DispatchState.IDLE_NO_BET,
            armed_slice_id=None,
        )

    plan.dirty = DirtyState.CLEAN
    plan.dirty_reason = None

    bootstrap_at = datetime(2026, 8, 9, 19, 11, 46, tzinfo=UTC)
    bundle.decisions["migrate-c16"] = DecisionEntry(
        id="migrate-c16",
        event_type=DecisionEventType.ESCAPE_HATCH_REPAIR.value,
        at=bootstrap_at,
        body=(
            "Bootstrap RepoPlan from Shape Up Postgres dump "
            "(backup/circleai_20260809_191146.sql). Historical decision_log rows "
            "were not replayed; dispatch is await_dispatch with no arm or claim."
        ),
        payload={"source": "shapeup_migration", "dump": "circleai_20260809_191146.sql"},
    )

    bundle.manifest.revision = 1
    return bundle


def migrate_shapeup_dump(sql_path: str) -> RepoPlanBundle:
    """Load dump from path and return migrated RepoPlanBundle."""
    from circleai.migration.shapeup_dump import load_shapeup_snapshot

    snapshot = load_shapeup_snapshot(sql_path)
    return migrate_shapeup_snapshot(snapshot)
