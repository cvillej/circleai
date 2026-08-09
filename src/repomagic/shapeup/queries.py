from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from repomagic.shapeup.models import (
    Bet,
    BetDecision,
    CircuitBreaker,
    Cycle,
    CyclePhase,
    Horizon,
    Pitch,
    PitchDependency,
    PitchStatus,
    Scope,
    ScopeStatus,
)

OPEN_SCOPE_STATUSES = (
    ScopeStatus.UNSTARTED,
    ScopeStatus.UPHILL,
    ScopeStatus.DOWNHILL,
)

SCOPE_STATUS_PRIORITY = {
    ScopeStatus.UPHILL: 0,
    ScopeStatus.UNSTARTED: 1,
    ScopeStatus.DOWNHILL: 2,
}

CYCLE_PHASE_PRIORITY = {
    CyclePhase.BUILDING: 0,
    CyclePhase.SHAPING: 1,
    CyclePhase.COOLDOWN: 2,
}


@dataclass
class NextScope:
    scope_id: int
    bet_id: int
    pitch_external_id: str | None
    pitch_title: str
    scope_name: str
    status: ScopeStatus
    reason: str
    cycle_name: str | None = None


@dataclass
class StatusSummary:
    current_cycle: Cycle | None
    h1_bets: list[Bet]
    open_rabbit_holes: list[str]


@dataclass
class NextRecommendation:
    mode: str
    work: str
    why: str
    gate: str | None = None
    focus_cycle_name: str | None = None
    pitch_external_id: str | None = None
    bet_id: int | None = None
    scope_id: int | None = None
    scope_name: str | None = None
    dependency_blockers: list[str] = field(default_factory=list)
    hygiene: list[str] = field(default_factory=list)
    scopes: list[NextScope] = field(default_factory=list)

    @property
    def primary_action(self) -> str:
        """Backward-compatible alias for work (product answer)."""
        return self.work


def _work_from_scope(
    *,
    pitch_external_id: str | None,
    pitch_title: str,
    scope_name: str,
    verb: str = "Build/shape",
) -> str:
    pitch = pitch_external_id or pitch_title
    return f"{verb}: {scope_name} ({pitch} — {pitch_title})"


def get_horizon_by_code(session: Session, code: str) -> Horizon | None:
    return session.scalar(select(Horizon).where(Horizon.code == code))


def is_test_cycle(cycle: Cycle) -> bool:
    return cycle.name.startswith("cycle-test-")


def list_cycles(session: Session) -> list[Cycle]:
    return list(session.scalars(select(Cycle).order_by(Cycle.starts_on.desc())).all())


def pitch_dependency_blockers(session: Session, pitch_id: int) -> list[str]:
    deps = session.scalars(
        select(PitchDependency).where(PitchDependency.pitch_id == pitch_id)
    ).all()
    blockers: list[str] = []
    for dep in deps:
        required = session.get(Pitch, dep.depends_on_pitch_id)
        if required is None:
            blockers.append(f"missing#{dep.depends_on_pitch_id}")
            continue
        if required.status != PitchStatus.DONE:
            blockers.append(required.external_id or required.title)
    return blockers


def deps_satisfied(session: Session, pitch_id: int) -> bool:
    return not pitch_dependency_blockers(session, pitch_id)


def _scope_reason(status: ScopeStatus) -> str:
    return {
        ScopeStatus.UPHILL: "Resolve unknowns first (uphill).",
        ScopeStatus.UNSTARTED: "Scope not started.",
        ScopeStatus.DOWNHILL: "Continue execution (downhill).",
    }.get(status, "Active scope.")


def _h1_bets_query(session: Session, *, circuit: CircuitBreaker | None = None):
    h1 = get_horizon_by_code(session, "H1")
    if h1 is None:
        return None, None
    stmt = (
        select(Bet)
        .join(Pitch)
        .join(Cycle)
        .where(
            Bet.decision == BetDecision.BET,
            Pitch.horizon_id == h1.id,
            Cycle.phase != CyclePhase.CLOSED,
        )
        .options(
            joinedload(Bet.pitch),
            joinedload(Bet.cycle),
            joinedload(Bet.scopes),
        )
    )
    if circuit is not None:
        stmt = stmt.where(Bet.circuit_breaker == circuit)
    return h1, list(session.scalars(stmt).unique().all())


def collect_building_scopes(session: Session, limit: int = 10) -> list[NextScope]:
    _, bets = _h1_bets_query(session, circuit=CircuitBreaker.IN_PROGRESS)
    if not bets:
        return []

    candidates: list[tuple[tuple, NextScope]] = []
    for bet in bets:
        for scope in bet.scopes:
            if scope.status not in OPEN_SCOPE_STATUSES:
                continue
            item = NextScope(
                scope_id=scope.id,
                bet_id=bet.id,
                pitch_external_id=bet.pitch.external_id,
                pitch_title=bet.pitch.title,
                scope_name=scope.name,
                status=scope.status,
                reason=_scope_reason(scope.status),
                cycle_name=bet.cycle.name,
            )
            key = (
                0 if not is_test_cycle(bet.cycle) else 1,
                SCOPE_STATUS_PRIORITY.get(scope.status, 99),
                scope.sort_order,
                -bet.cycle.starts_on.toordinal(),
            )
            candidates.append((key, item))

    candidates.sort(key=lambda x: x[0])
    return [item for _, item in candidates[:limit]]


def collect_stopped_ready_bets(session: Session) -> list[Bet]:
    _, bets = _h1_bets_query(session, circuit=CircuitBreaker.STOPPED)
    if not bets:
        return []
    ready = [
        bet
        for bet in bets
        if deps_satisfied(session, bet.pitch_id)
        and any(s.status in OPEN_SCOPE_STATUSES for s in bet.scopes)
    ]
    ready.sort(
        key=lambda b: (
            0 if not is_test_cycle(b.cycle) else 1,
            CYCLE_PHASE_PRIORITY.get(b.cycle.phase, 99),
            -b.cycle.starts_on.toordinal(),
            b.pitch.external_id or b.pitch.title,
        )
    )
    return ready


def collect_shaped_ready_pitches(session: Session) -> list[Pitch]:
    h1 = get_horizon_by_code(session, "H1")
    if h1 is None:
        return []
    pitches = list(
        session.scalars(
            select(Pitch).where(
                Pitch.horizon_id == h1.id,
                Pitch.status == PitchStatus.SHAPED,
            )
        ).all()
    )
    ready: list[Pitch] = []
    for pitch in pitches:
        if not deps_satisfied(session, pitch.id):
            continue
        open_bet = session.scalar(
            select(Bet)
            .join(Cycle)
            .where(
                Bet.pitch_id == pitch.id,
                Bet.decision == BetDecision.BET,
                Bet.circuit_breaker.in_(
                    (CircuitBreaker.IN_PROGRESS, CircuitBreaker.STOPPED)
                ),
                Cycle.phase != CyclePhase.CLOSED,
            )
            .limit(1)
        )
        if open_bet is not None:
            continue
        ready.append(pitch)
    ready.sort(key=lambda p: (p.external_id or p.title))
    return ready


def collect_hygiene(session: Session) -> list[str]:
    notes: list[str] = []
    cycles = list_cycles(session)
    for cycle in cycles:
        if cycle.phase == CyclePhase.CLOSED:
            continue
        if is_test_cycle(cycle) and cycle.phase == CyclePhase.BUILDING:
            notes.append(
                f"Ephemeral test cycle {cycle.name} still BUILDING — close or ignore for focus."
            )
        if cycle.phase == CyclePhase.BUILDING and not is_test_cycle(cycle):
            in_progress = session.scalar(
                select(Bet.id)
                .where(
                    Bet.cycle_id == cycle.id,
                    Bet.decision == BetDecision.BET,
                    Bet.circuit_breaker == CircuitBreaker.IN_PROGRESS,
                )
                .limit(1)
            )
            if in_progress is None:
                notes.append(
                    f"Building cycle {cycle.name} has no in-progress bets — cooldown or activate work."
                )
    return notes


def get_focus_cycle(session: Session) -> Cycle | None:
    """Prefer cycles with actionable H1 work; never let empty test BUILDING hide real work."""
    building = collect_building_scopes(session, limit=1)
    if building and building[0].cycle_name:
        return session.scalar(
            select(Cycle).where(Cycle.name == building[0].cycle_name)
        )

    stopped = collect_stopped_ready_bets(session)
    if stopped:
        non_test = [b for b in stopped if not is_test_cycle(b.cycle)]
        return (non_test or stopped)[0].cycle

    shaped = collect_shaped_ready_pitches(session)
    if shaped:
        # Prefer earliest non-closed non-test shaping/building cycle.
        for phase in (CyclePhase.BUILDING, CyclePhase.SHAPING, CyclePhase.COOLDOWN):
            cycle = session.scalar(
                select(Cycle)
                .where(
                    Cycle.phase == phase,
                    ~Cycle.name.startswith("cycle-test-"),
                )
                .order_by(Cycle.starts_on.asc())
                .limit(1)
            )
            if cycle is not None:
                return cycle

    for phase in (CyclePhase.BUILDING, CyclePhase.COOLDOWN, CyclePhase.SHAPING):
        cycle = session.scalar(
            select(Cycle)
            .where(
                Cycle.phase == phase,
                ~Cycle.name.startswith("cycle-test-"),
            )
            .order_by(Cycle.starts_on.desc())
            .limit(1)
        )
        if cycle is not None:
            return cycle

    # Last resort: any non-closed cycle including test.
    for phase in (CyclePhase.BUILDING, CyclePhase.COOLDOWN, CyclePhase.SHAPING):
        cycle = session.scalar(
            select(Cycle)
            .where(Cycle.phase == phase)
            .order_by(Cycle.starts_on.desc())
            .limit(1)
        )
        if cycle is not None:
            return cycle
    return None


def get_current_cycle(session: Session) -> Cycle | None:
    """Alias for focus cycle (status/next stay aligned)."""
    return get_focus_cycle(session)


def get_status_summary(session: Session) -> StatusSummary:
    current_cycle = get_focus_cycle(session)
    h1 = get_horizon_by_code(session, "H1")
    h1_bets: list[Bet] = []

    if h1 and current_cycle:
        stmt = (
            select(Bet)
            .join(Pitch)
            .where(
                Bet.cycle_id == current_cycle.id,
                Bet.decision == BetDecision.BET,
                Pitch.horizon_id == h1.id,
                Bet.circuit_breaker == CircuitBreaker.IN_PROGRESS,
            )
            .options(
                joinedload(Bet.pitch),
                joinedload(Bet.scopes).joinedload(Scope.hill_updates),
            )
        )
        h1_bets = list(session.scalars(stmt).unique().all())

    open_rabbit_holes: list[str] = []
    for bet in h1_bets:
        if bet.pitch.rabbit_holes_md:
            open_rabbit_holes.append(
                f"{bet.pitch.external_id or bet.pitch.title}: see pitch rabbit holes"
            )

    return StatusSummary(
        current_cycle=current_cycle,
        h1_bets=h1_bets,
        open_rabbit_holes=open_rabbit_holes,
    )


def get_next_scopes(session: Session, limit: int = 10) -> list[NextScope]:
    """Backward-compatible: open scopes from building recommendation only."""
    rec = get_whats_next(session, limit=limit)
    return rec.scopes


def get_whats_next(session: Session, limit: int = 10) -> NextRecommendation:
    hygiene = collect_hygiene(session)
    focus = get_focus_cycle(session)
    focus_name = focus.name if focus else None

    building = collect_building_scopes(session, limit=limit)
    if building:
        top = building[0]
        return NextRecommendation(
            mode="building_scopes",
            work=_work_from_scope(
                pitch_external_id=top.pitch_external_id,
                pitch_title=top.pitch_title,
                scope_name=top.scope_name,
            ),
            why=top.reason,
            focus_cycle_name=top.cycle_name or focus_name,
            pitch_external_id=top.pitch_external_id,
            bet_id=top.bet_id,
            scope_id=top.scope_id,
            scope_name=top.scope_name,
            hygiene=hygiene,
            scopes=building,
        )

    stopped = collect_stopped_ready_bets(session)
    if stopped:
        bet = stopped[0]
        pitch_id = bet.pitch.external_id or bet.pitch.title
        open_scopes = [
            s
            for s in sorted(bet.scopes, key=lambda x: x.sort_order)
            if s.status in OPEN_SCOPE_STATUSES
        ]
        top_scope = open_scopes[0] if open_scopes else None
        work = (
            _work_from_scope(
                pitch_external_id=bet.pitch.external_id,
                pitch_title=bet.pitch.title,
                scope_name=top_scope.name,
            )
            if top_scope
            else f"Build/shape: {pitch_id} — {bet.pitch.title}"
        )
        return NextRecommendation(
            mode="activate_stopped",
            work=work,
            gate=(
                f"uv run repomagic-shapeup cycle activate --name {bet.cycle.name}"
            ),
            why=(
                f"Next work is ready on {pitch_id}; cycle {bet.cycle.name} has a "
                "STOPPED bet (already decided) — unlock then execute the scope."
            ),
            focus_cycle_name=bet.cycle.name,
            pitch_external_id=bet.pitch.external_id,
            bet_id=bet.id,
            scope_id=top_scope.id if top_scope else None,
            scope_name=top_scope.name if top_scope else None,
            dependency_blockers=[],
            hygiene=hygiene,
            scopes=[
                NextScope(
                    scope_id=s.id,
                    bet_id=bet.id,
                    pitch_external_id=bet.pitch.external_id,
                    pitch_title=bet.pitch.title,
                    scope_name=s.name,
                    status=s.status,
                    reason="Ready once cycle is activated.",
                    cycle_name=bet.cycle.name,
                )
                for s in open_scopes
            ][:limit],
        )

    shaped = collect_shaped_ready_pitches(session)
    if shaped:
        pitch = shaped[0]
        cycle_hint = focus_name or "CYCLE"
        return NextRecommendation(
            mode="place_bet",
            work=(
                f"Shape/build: {pitch.title} ({pitch.external_id}) — "
                "bet not placed yet (betting-table decision)."
            ),
            gate=(
                f"uv run repomagic-shapeup bet place --pitch {pitch.external_id} "
                f"--cycle {cycle_hint}"
            ),
            why=(
                f"Pitch {pitch.external_id} is SHAPED, dependencies satisfied, "
                "and has no open BET on a non-closed cycle."
            ),
            focus_cycle_name=focus_name,
            pitch_external_id=pitch.external_id,
            hygiene=hygiene,
        )

    # Blocked next pitch (deps unmet) → shaping / cooldown messaging
    h1 = get_horizon_by_code(session, "H1")
    if h1:
        candidates = list(
            session.scalars(
                select(Pitch)
                .where(
                    Pitch.horizon_id == h1.id,
                    Pitch.status.in_((PitchStatus.SHAPED, PitchStatus.BET)),
                )
                .order_by(Pitch.external_id)
            ).all()
        )
        for pitch in candidates:
            blockers = pitch_dependency_blockers(session, pitch.id)
            if not blockers:
                continue
            mode = "shaping"
            if focus and focus.phase == CyclePhase.COOLDOWN:
                mode = "cooldown_hygiene"
            return NextRecommendation(
                mode=mode,
                work=(
                    f"Wait: {pitch.external_id} ({pitch.title}) is blocked until "
                    f"{', '.join(blockers)} are DONE"
                ),
                why="Next shaped/bet pitch is blocked by unfinished dependencies.",
                focus_cycle_name=focus_name,
                pitch_external_id=pitch.external_id,
                dependency_blockers=blockers,
                hygiene=hygiene,
            )

    if focus and focus.phase == CyclePhase.COOLDOWN:
        return NextRecommendation(
            mode="cooldown_hygiene",
            work="Cool-down hygiene: close empty building cycles; shape or bet next H1 pitch.",
            why=f"Focus cycle {focus.name} is in cooldown with no actionable scopes/bets.",
            focus_cycle_name=focus_name,
            hygiene=hygiene,
        )

    if focus and focus.phase == CyclePhase.SHAPING:
        return NextRecommendation(
            mode="shaping",
            work=(
                f"Continue shaping on cycle {focus.name}; add scopes or place bets when ready."
            ),
            why="No in-progress scopes and no dependency-ready STOPPED/SHAPED pitches.",
            focus_cycle_name=focus_name,
            hygiene=hygiene,
        )

    return NextRecommendation(
        mode="idle",
        work=(
            "Nothing actionable. Close empty building cycles, mark pitches DONE, "
            "add scopes, or place bets."
        ),
        why="No open H1 scopes, STOPPED bets with deps met, or SHAPED pitches ready to bet.",
        focus_cycle_name=focus_name,
        hygiene=hygiene,
    )


def list_pitches(session: Session, horizon_code: str | None = None) -> list[Pitch]:
    stmt = select(Pitch).order_by(Pitch.external_id, Pitch.title)
    if horizon_code:
        stmt = stmt.join(Horizon).where(Horizon.code == horizon_code)
    return list(session.scalars(stmt).all())


def get_pitch_by_external_id(session: Session, external_id: str) -> Pitch | None:
    return session.scalar(select(Pitch).where(Pitch.external_id == external_id))


def list_bets(session: Session, cycle_name: str | None = None) -> list[Bet]:
    stmt = (
        select(Bet)
        .join(Pitch)
        .join(Cycle)
        .options(joinedload(Bet.pitch), joinedload(Bet.cycle))
        .order_by(Bet.decided_at.desc())
    )
    if cycle_name:
        stmt = stmt.where(Cycle.name == cycle_name)
    return list(session.scalars(stmt).unique().all())
