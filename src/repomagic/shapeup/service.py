from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from repomagic.shapeup.audit import (
    AuditFinding,
    audit_errors,
    audit_shapeup,
    default_docs_root,
    parse_docs_done_scope_ids,
)
from repomagic.shapeup.commit_msg import CommitScopeCloseResult, commit_subject, parse_closes_scope_ids

from repomagic.shapeup.models import (
    Appetite,
    Bet,
    BetDecision,
    CircuitBreaker,
    Cycle,
    CyclePhase,
    DecisionLog,
    HillPhase,
    HillUpdate,
    Pitch,
    PitchDependency,
    PitchStatus,
    Scope,
    ScopeStatus,
)
from repomagic.shapeup.queries import (
    collect_stopped_ready_bets,
    deps_satisfied,
    get_current_cycle,
    get_horizon_by_code,
    get_next_scopes,
    get_pitch_by_external_id,
    get_status_summary,
    get_whats_next,
    list_bets,
    list_cycles,
    list_pitches,
)

CYCLE7_NAME = "cycle-7-post-p7-backlog"
CYCLE8_NAME = "cycle-8-p20-commit-aware"
CYCLE9_NAME = "cycle-9-post-p20-backlog"


@dataclass(frozen=True)
class DoctorFinding:
    kind: str
    message: str


def parse_architecture_done_scope_ids(text: str) -> set[int]:
    """Return scope ids marked done via strikethrough in ARCHITECTURE open-slices."""
    return parse_docs_done_scope_ids(text, doc_path="ARCHITECTURE.md")


def default_architecture_path() -> Path:
    return default_docs_root() / "ARCHITECTURE.md"


@dataclass(frozen=True)
class ScopeCloseResult:
    scope: Scope
    decision_id: int | None
    next_work: str


class ShapeUpService:
    def __init__(self, session: Session):
        self.session = session

    def create_cycle(
        self,
        name: str,
        starts_on: date,
        ends_on: date,
        phase: CyclePhase,
        notes: str | None = None,
    ) -> Cycle:
        cycle = Cycle(
            name=name,
            starts_on=starts_on,
            ends_on=ends_on,
            phase=phase,
            notes=notes,
        )
        self.session.add(cycle)
        self.session.flush()
        return cycle

    def current_cycle(self) -> Cycle | None:
        return get_current_cycle(self.session)

    def list_cycles(self) -> list[Cycle]:
        return list_cycles(self.session)

    def create_pitch(
        self,
        *,
        external_id: str | None,
        title: str,
        problem: str,
        appetite: Appetite,
        horizon_code: str,
        solution_md: str | None = None,
        rabbit_holes_md: str | None = None,
        no_gos_md: str | None = None,
        done_when_md: str | None = None,
        status: PitchStatus = PitchStatus.SHAPED,
    ) -> Pitch:
        horizon = get_horizon_by_code(self.session, horizon_code)
        if horizon is None:
            raise ValueError(f"Unknown horizon code: {horizon_code}")

        pitch = Pitch(
            external_id=external_id,
            title=title,
            problem=problem,
            appetite=appetite,
            horizon_id=horizon.id,
            solution_md=solution_md,
            rabbit_holes_md=rabbit_holes_md,
            no_gos_md=no_gos_md,
            done_when_md=done_when_md,
            status=status,
        )
        self.session.add(pitch)
        self.session.flush()
        return pitch

    def get_pitch(self, external_id: str) -> Pitch | None:
        return get_pitch_by_external_id(self.session, external_id)

    def list_pitches(self, horizon_code: str | None = None) -> list[Pitch]:
        return list_pitches(self.session, horizon_code)

    def place_bet(
        self,
        *,
        pitch_external_id: str,
        cycle_name: str,
        notes: str | None = None,
    ) -> Bet:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        if pitch is None:
            raise ValueError(f"Unknown pitch: {pitch_external_id}")

        cycle = self.session.scalar(select(Cycle).where(Cycle.name == cycle_name))
        if cycle is None:
            raise ValueError(f"Unknown cycle: {cycle_name}")

        existing = self.session.scalar(
            select(Bet).where(
                Bet.pitch_id == pitch.id,
                Bet.cycle_id == cycle.id,
                Bet.decision == BetDecision.BET,
            )
        )
        if existing is not None:
            existing.circuit_breaker = CircuitBreaker.IN_PROGRESS
            if notes:
                existing.notes = notes
            pitch.status = PitchStatus.BET
            self.session.flush()
            return existing

        bet = Bet(
            pitch_id=pitch.id,
            cycle_id=cycle.id,
            decision=BetDecision.BET,
            circuit_breaker=CircuitBreaker.IN_PROGRESS,
            notes=notes,
        )
        pitch.status = PitchStatus.BET
        self.session.add(bet)
        self.session.flush()
        return bet

    def pass_pitch(
        self,
        *,
        pitch_external_id: str,
        cycle_name: str,
        notes: str | None = None,
    ) -> Bet:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        if pitch is None:
            raise ValueError(f"Unknown pitch: {pitch_external_id}")

        cycle = self.session.scalar(select(Cycle).where(Cycle.name == cycle_name))
        if cycle is None:
            raise ValueError(f"Unknown cycle: {cycle_name}")

        bet = Bet(
            pitch_id=pitch.id,
            cycle_id=cycle.id,
            decision=BetDecision.PASS,
            circuit_breaker=CircuitBreaker.STOPPED,
            notes=notes,
        )
        pitch.status = PitchStatus.SHELVED
        self.session.add(bet)
        self.session.flush()
        return bet

    def kill_pitch(
        self,
        external_id: str,
        *,
        note: str | None = None,
    ) -> Pitch | None:
        """Mark pitch killed; cut open scopes. Idempotent."""
        pitch = get_pitch_by_external_id(self.session, external_id)
        if pitch is None:
            return None
        if pitch.status == PitchStatus.KILLED:
            return pitch
        pitch.status = PitchStatus.KILLED
        for scope in self.list_scopes_for_pitch(external_id):
            if scope.status not in (ScopeStatus.DONE, ScopeStatus.CUT):
                self.cut_scope(scope.id, note=note or f"Killed pitch {external_id}")
        self.session.flush()
        return pitch

    def list_bets(self, cycle_name: str | None = None) -> list[Bet]:
        return list_bets(self.session, cycle_name)

    def add_scope(
        self,
        *,
        pitch_external_id: str,
        name: str,
        description: str | None = None,
        sort_order: int = 0,
        status: ScopeStatus = ScopeStatus.UNSTARTED,
    ) -> Scope:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        if pitch is None:
            raise ValueError(f"Unknown pitch: {pitch_external_id}")

        bet = self.session.scalar(
            select(Bet)
            .where(
                Bet.pitch_id == pitch.id,
                Bet.decision == BetDecision.BET,
                Bet.circuit_breaker == CircuitBreaker.IN_PROGRESS,
            )
            .order_by(Bet.decided_at.desc())
            .limit(1)
        )
        if bet is None:
            raise ValueError(f"No active bet for pitch: {pitch_external_id}")

        scope = Scope(
            bet_id=bet.id,
            name=name,
            description=description,
            sort_order=sort_order,
            status=status,
        )
        self.session.add(scope)
        self.session.flush()
        return scope

    def cut_scope(self, scope_id: int, note: str | None = None) -> Scope:
        scope = self.session.get(Scope, scope_id)
        if scope is None:
            raise ValueError(f"Unknown scope: {scope_id}")

        scope.status = ScopeStatus.CUT
        if note:
            self.record_hill_update(scope_id=scope_id, phase=HillPhase.DOWNHILL, note=note)
        self.session.flush()
        return scope

    def list_scopes_for_pitch(self, pitch_external_id: str) -> list[Scope]:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        if pitch is None:
            raise ValueError(f"Unknown pitch: {pitch_external_id}")

        bet = self.session.scalar(
            select(Bet)
            .where(Bet.pitch_id == pitch.id, Bet.decision == BetDecision.BET)
            .order_by(Bet.decided_at.desc())
            .limit(1)
        )
        if bet is None:
            return []
        return list(bet.scopes)

    def record_hill_update(
        self,
        *,
        scope_id: int,
        phase: HillPhase,
        note: str | None = None,
        position_pct: int | None = None,
    ) -> HillUpdate:
        scope = self.session.get(Scope, scope_id)
        if scope is None:
            raise ValueError(f"Unknown scope: {scope_id}")

        if scope.status not in (ScopeStatus.DONE, ScopeStatus.CUT):
            if phase == HillPhase.UPHILL:
                scope.status = ScopeStatus.UPHILL
            elif phase == HillPhase.DOWNHILL:
                scope.status = ScopeStatus.DOWNHILL

        update = HillUpdate(
            scope_id=scope_id,
            phase=phase,
            note=note,
            position_pct=position_pct,
        )
        self.session.add(update)
        self.session.flush()
        return update

    def mark_scope_done(self, scope_id: int, note: str | None = None) -> Scope:
        scope = self.session.get(Scope, scope_id)
        if scope is None:
            raise ValueError(f"Unknown scope: {scope_id}")

        scope.status = ScopeStatus.DONE
        update = HillUpdate(
            scope_id=scope_id,
            phase=HillPhase.DOWNHILL,
            note=note or "Scope complete.",
            position_pct=100,
        )
        self.session.add(update)
        self.session.flush()
        return scope

    def record_decision(
        self,
        *,
        subject_type: str,
        subject_id: int,
        kind: str,
        body_md: str,
    ) -> DecisionLog:
        entry = DecisionLog(
            subject_type=subject_type,
            subject_id=subject_id,
            kind=kind,
            body_md=body_md,
        )
        self.session.add(entry)
        self.session.flush()
        return entry

    def list_decisions(
        self,
        *,
        subject_type: str | None = None,
        subject_id: int | None = None,
    ) -> list[DecisionLog]:
        stmt = select(DecisionLog).order_by(DecisionLog.id)
        if subject_type is not None:
            stmt = stmt.where(DecisionLog.subject_type == subject_type)
        if subject_id is not None:
            stmt = stmt.where(DecisionLog.subject_id == subject_id)
        return list(self.session.scalars(stmt).all())

    def audit(self, *, strict: bool = False) -> list[AuditFinding]:
        return audit_shapeup(self.session, strict=strict)

    def close_scope(
        self,
        scope_id: int,
        *,
        note: str | None = None,
        decision_kind: str | None = None,
        decision_body: str | None = None,
    ) -> ScopeCloseResult:
        """Mark a scope done and optionally record a decision in one step."""
        scope = self.mark_scope_done(scope_id, note=note)
        decision_id: int | None = None
        if decision_kind is not None and decision_body is not None:
            entry = self.record_decision(
                subject_type="scope",
                subject_id=scope_id,
                kind=decision_kind,
                body_md=decision_body,
            )
            decision_id = entry.id
        next_work = self.whats_next(limit=1).work
        return ScopeCloseResult(
            scope=scope,
            decision_id=decision_id,
            next_work=next_work,
        )

    def close_scopes_from_commit_message(self, message: str) -> list[CommitScopeCloseResult]:
        """Close scopes listed in Closes-Scope trailers; idempotent for already-done scopes."""
        scope_ids = parse_closes_scope_ids(message)
        if not scope_ids:
            return []

        subject = commit_subject(message)
        results: list[CommitScopeCloseResult] = []
        for scope_id in scope_ids:
            scope = self.session.get(Scope, scope_id)
            if scope is None:
                raise ValueError(f"Unknown scope: {scope_id}")
            if scope.status == ScopeStatus.DONE:
                results.append(
                    CommitScopeCloseResult(
                        scope_id=scope_id,
                        scope_name=scope.name,
                        closed=False,
                    )
                )
                continue
            close_result = self.close_scope(
                scope_id,
                note=f"{subject} (no plan update)",
                decision_kind="built",
                decision_body=subject,
            )
            results.append(
                CommitScopeCloseResult(
                    scope_id=scope_id,
                    scope_name=close_result.scope.name,
                    closed=True,
                    decision_id=close_result.decision_id,
                )
            )
        return results

    def doctor(self) -> list[DoctorFinding]:
        """Report Shape Up desync errors (delegates to audit, errors only)."""
        return [
            DoctorFinding(kind=finding.kind, message=finding.message)
            for finding in audit_errors(self.audit(strict=False))
        ]

    def status(self):
        return get_status_summary(self.session)

    def next_scopes(self, limit: int = 10):
        return get_next_scopes(self.session, limit=limit)

    def whats_next(self, limit: int = 10):
        return get_whats_next(self.session, limit=limit)

    def add_pitch_dependency(
        self, pitch_external_id: str, depends_on_external_id: str
    ) -> PitchDependency:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        if pitch is None:
            raise ValueError(f"Unknown pitch: {pitch_external_id}")
        depends_on = get_pitch_by_external_id(self.session, depends_on_external_id)
        if depends_on is None:
            raise ValueError(f"Unknown pitch: {depends_on_external_id}")
        if pitch.id == depends_on.id:
            raise ValueError("A pitch cannot depend on itself.")

        existing = self.session.get(
            PitchDependency, {"pitch_id": pitch.id, "depends_on_pitch_id": depends_on.id}
        )
        if existing is not None:
            return existing

        dep = PitchDependency(pitch_id=pitch.id, depends_on_pitch_id=depends_on.id)
        self.session.add(dep)
        self.session.flush()
        return dep

    def remove_pitch_dependency(
        self, pitch_external_id: str, depends_on_external_id: str
    ) -> None:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        depends_on = get_pitch_by_external_id(self.session, depends_on_external_id)
        if pitch is None or depends_on is None:
            return
        existing = self.session.get(
            PitchDependency, {"pitch_id": pitch.id, "depends_on_pitch_id": depends_on.id}
        )
        if existing is not None:
            self.session.delete(existing)
            self.session.flush()

    def ensure_default_pitch_dependencies(self) -> None:
        """Idempotent sequencing edges: P3←P1/P2, P4←P3, plus post-P7 backlog."""
        edges = (("P3", "P1"), ("P3", "P2"), ("P4", "P3"))
        for pitch_id, depends_on in edges:
            if get_pitch_by_external_id(self.session, pitch_id) is None:
                continue
            if get_pitch_by_external_id(self.session, depends_on) is None:
                continue
            self.add_pitch_dependency(pitch_id, depends_on)
        self.ensure_p3_tracer_scopes()
        self.ensure_p4_fastapi_scopes()
        self.ensure_post_p7_backlog_plan()
        self.ensure_post_p20_backlog_plan()

    def ensure_p4_fastapi_scopes(self) -> None:
        """Idempotent P4 scope list for cycle-2-tracer-shaping."""
        if get_pitch_by_external_id(self.session, "P4") is None:
            return

        cycle_name = "cycle-2-tracer-shaping"
        scopes_spec: list[tuple[str, int, str | None]] = [
            (
                "FastAPI entry/sink heuristic table",
                1,
                "Doc section in ENTRY_SINK_DISCOVERY.md listing heuristic ids + confidence.",
            ),
            (
                "Python parse + extract skeleton",
                2,
                "PythonParser / PythonExtractor emit ParseUnit + ExtractBundle; run_python_pipeline.",
            ),
            (
                "FastAPI route entry labels",
                3,
                "@router.post / @app.get -> http_handler entries with discovery_confidence confident.",
            ),
            (
                "SQLModel/session DB sink labels",
                4,
                "session.add/commit/refresh/exec -> db sinks; unused crud.create_item hypothesis only.",
            ),
            (
                "Thin Depends / Annotated wiring",
                5,
                "Resolve SessionDep / CurrentUser / Depends(fn) as thin framework hops.",
            ),
            (
                "Import-aware Python resolve + path green",
                6,
                "Module-import edges; GraphIndex path on r1-fastapi-slice; loader dispatch for .py trees.",
            ),
        ]
        for name, order, description in scopes_spec:
            scope = self.add_scope_on_cycle(
                pitch_external_id="P4",
                cycle_name=cycle_name,
                name=name,
                description=description,
                sort_order=order,
            )
            scope.sort_order = order
            if description is not None:
                scope.description = description
        self.session.flush()

    def ensure_p3_tracer_scopes(self) -> None:
        """Idempotent P3 scope list for cycle-2-tracer-shaping (shaping + build order)."""
        if get_pitch_by_external_id(self.session, "P3") is None:
            return

        cycle_name = "cycle-2-tracer-shaping"
        scopes_spec: list[tuple[str, int, str | None]] = [
            ("MCP tool contract sketch", 1, None),
            ("Entry/sink discovery model", 2, None),
            (
                "Stage IR / extract type sketch",
                3,
                "Docs-only IR for symbols, call sites, imports, candidate entries/sinks.",
            ),
            (
                "Parse/extract/resolve stub interfaces",
                4,
                "Go/Python stubs implementing stage contracts.",
            ),
            ("Same-file control green", 5, None),
            (
                "Import-aware cross-package edges on R2",
                6,
                (
                    "Strict import-aware resolve in Python stages/go: confident "
                    "import_resolved only with import proof; interface-field hops "
                    "unresolved (framework_opaque). No unique-implementor or DI wiring."
                ),
            ),
            (
                "Entry + DB sink labels",
                7,
                (
                    "Wire Go Extract heuristics for entry + DB sink candidates on R2 "
                    "(openapi_server_interface, generated_query_func) and Chi/sqlx mini "
                    "fixture (chi_route_method, sql_exec_method). Config sinks cut. "
                    "Proof: tests/test_r2_entry_sink_labels.py, test_chi_sqlx_labels.py."
                ),
            ),
            ("MCP path tool with confident vs hypothesis", 8, None),
            (
                "Thin constructor wiring for interface fields",
                9,
                (
                    "Follow New* / assignments (e.g. cmd/rest-server) to bind interface "
                    "fields to concrete imported types; enable confident R2 create-path "
                    "hops without name-only matching. Cut if suite accepts honest partial."
                ),
            ),
            (
                "Hypothesis name_heuristic edges for path",
                10,
                (
                    "Emit labeled name_heuristic/hypothesis edges for "
                    "include_hypotheses=true; never confident. Coordinate with MCP path tool."
                ),
            ),
        ]
        for name, order, description in scopes_spec:
            scope = self.add_scope_on_cycle(
                pitch_external_id="P3",
                cycle_name=cycle_name,
                name=name,
                description=description,
                sort_order=order,
            )
            scope.sort_order = order
            if description is not None:
                scope.description = description
        self.session.flush()

    def close_ephemeral_test_cycles(self) -> None:
        """Close cycle-test-* cycles so they do not steal focus."""
        cycles = self.session.scalars(
            select(Cycle).where(
                Cycle.name.startswith("cycle-test-"),
                Cycle.phase != CyclePhase.CLOSED,
            )
        ).all()
        for cycle in cycles:
            cycle.phase = CyclePhase.CLOSED
        if cycles:
            self.session.flush()

    def update_pitch(
        self,
        external_id: str,
        *,
        title: str | None = None,
        problem: str | None = None,
        appetite: Appetite | None = None,
        solution_md: str | None = None,
        done_when_md: str | None = None,
        rabbit_holes_md: str | None = None,
        no_gos_md: str | None = None,
        status: PitchStatus | None = None,
        horizon_code: str | None = None,
    ) -> Pitch:
        pitch = get_pitch_by_external_id(self.session, external_id)
        if pitch is None:
            raise ValueError(f"Unknown pitch: {external_id}")
        if title is not None:
            pitch.title = title
        if problem is not None:
            pitch.problem = problem
        if appetite is not None:
            pitch.appetite = appetite
        if solution_md is not None:
            pitch.solution_md = solution_md
        if done_when_md is not None:
            pitch.done_when_md = done_when_md
        if rabbit_holes_md is not None:
            pitch.rabbit_holes_md = rabbit_holes_md
        if no_gos_md is not None:
            pitch.no_gos_md = no_gos_md
        if status is not None:
            pitch.status = status
        if horizon_code is not None:
            horizon = get_horizon_by_code(self.session, horizon_code)
            if horizon is None:
                raise ValueError(f"Unknown horizon code: {horizon_code}")
            pitch.horizon_id = horizon.id
        self.session.flush()
        if horizon_code is not None:
            self.session.refresh(pitch)
        return pitch

    def set_pitch_horizon(self, external_id: str, horizon_code: str) -> Pitch:
        return self.update_pitch(external_id, horizon_code=horizon_code)

    def set_cycle_phase(self, cycle_name: str, phase: CyclePhase) -> Cycle:
        cycle = self.session.scalar(select(Cycle).where(Cycle.name == cycle_name))
        if cycle is None:
            raise ValueError(f"Unknown cycle: {cycle_name}")
        cycle.phase = phase
        self.session.flush()
        return cycle

    def get_active_bet(self, pitch_external_id: str) -> Bet | None:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        if pitch is None:
            return None
        return self.session.scalar(
            select(Bet)
            .where(
                Bet.pitch_id == pitch.id,
                Bet.decision == BetDecision.BET,
                Bet.circuit_breaker == CircuitBreaker.IN_PROGRESS,
            )
            .order_by(Bet.decided_at.desc())
            .limit(1)
        )

    def ship_bet(self, pitch_external_id: str, note: str | None = None) -> Bet:
        bet = self.get_active_bet(pitch_external_id)
        if bet is None:
            raise ValueError(f"No in-progress bet for pitch: {pitch_external_id}")
        bet.circuit_breaker = CircuitBreaker.SHIPPED
        if note:
            bet.notes = note
        bet.pitch.status = PitchStatus.DONE
        self.session.flush()
        return bet

    def unbet_pitch(self, pitch_external_id: str, notes: str | None = None) -> None:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        if pitch is None:
            raise ValueError(f"Unknown pitch: {pitch_external_id}")
        bets = self.session.scalars(
            select(Bet).where(Bet.pitch_id == pitch.id, Bet.decision == BetDecision.BET)
        ).all()
        for bet in bets:
            bet.decision = BetDecision.RESHAPE
            bet.circuit_breaker = CircuitBreaker.STOPPED
            if notes:
                bet.notes = notes
        pitch.status = PitchStatus.SHAPED
        self.session.flush()

    def ensure_bet_on_cycle(
        self,
        *,
        pitch_external_id: str,
        cycle_name: str,
        circuit_breaker: CircuitBreaker = CircuitBreaker.STOPPED,
        notes: str | None = None,
    ) -> Bet:
        pitch = get_pitch_by_external_id(self.session, pitch_external_id)
        if pitch is None:
            raise ValueError(f"Unknown pitch: {pitch_external_id}")
        cycle = self.session.scalar(select(Cycle).where(Cycle.name == cycle_name))
        if cycle is None:
            raise ValueError(f"Unknown cycle: {cycle_name}")

        bet = self.session.scalar(
            select(Bet).where(
                Bet.pitch_id == pitch.id,
                Bet.cycle_id == cycle.id,
                Bet.decision == BetDecision.BET,
            )
        )
        if bet is None:
            bet = Bet(
                pitch_id=pitch.id,
                cycle_id=cycle.id,
                decision=BetDecision.BET,
                circuit_breaker=circuit_breaker,
                notes=notes,
            )
            self.session.add(bet)
            if circuit_breaker == CircuitBreaker.IN_PROGRESS:
                pitch.status = PitchStatus.BET
        else:
            # Never downgrade an active build bet when re-seeding scopes.
            if not (
                bet.circuit_breaker == CircuitBreaker.IN_PROGRESS
                and circuit_breaker == CircuitBreaker.STOPPED
            ):
                bet.circuit_breaker = circuit_breaker
            if notes and bet.circuit_breaker == CircuitBreaker.STOPPED:
                bet.notes = notes
            if bet.circuit_breaker == CircuitBreaker.IN_PROGRESS:
                pitch.status = PitchStatus.BET
        self.session.flush()
        return bet

    def add_scope_on_cycle(
        self,
        *,
        pitch_external_id: str,
        cycle_name: str,
        name: str,
        description: str | None = None,
        sort_order: int = 0,
        status: ScopeStatus = ScopeStatus.UNSTARTED,
        circuit_breaker: CircuitBreaker = CircuitBreaker.STOPPED,
    ) -> Scope:
        bet = self.ensure_bet_on_cycle(
            pitch_external_id=pitch_external_id,
            cycle_name=cycle_name,
            circuit_breaker=circuit_breaker,
            notes=f"Scoped for {cycle_name}",
        )
        existing = self.session.scalar(
            select(Scope).where(Scope.bet_id == bet.id, Scope.name == name)
        )
        if existing is not None:
            return existing
        scope = Scope(
            bet_id=bet.id,
            name=name,
            description=description,
            sort_order=sort_order,
            status=status,
        )
        self.session.add(scope)
        self.session.flush()
        return scope

    def activate_cycle_bets(self, cycle_name: str) -> None:
        """Move cycle to building; activate only the next deps-satisfied STOPPED bet."""
        cycle = self.set_cycle_phase(cycle_name, CyclePhase.BUILDING)
        ready = [
            bet
            for bet in collect_stopped_ready_bets(self.session)
            if bet.cycle_id == cycle.id
        ]
        if not ready:
            candidates = list(
                self.session.scalars(
                    select(Bet)
                    .join(Pitch)
                    .where(
                        Bet.cycle_id == cycle.id,
                        Bet.decision == BetDecision.BET,
                        Bet.circuit_breaker == CircuitBreaker.STOPPED,
                    )
                ).all()
            )
            ready = sorted(
                [
                    bet
                    for bet in candidates
                    if deps_satisfied(self.session, bet.pitch_id)
                ],
                key=lambda b: b.pitch.external_id or b.pitch.title,
            )
        if not ready:
            return
        bet = ready[0]
        bet.circuit_breaker = CircuitBreaker.IN_PROGRESS
        bet.pitch.status = PitchStatus.BET
        self.session.flush()

    def ensure_cycle7_post_p7(self) -> Cycle:
        """Idempotent cycle-7 for post-P7 backlog bets."""
        cycle = self.session.scalar(select(Cycle).where(Cycle.name == CYCLE7_NAME))
        if cycle is not None:
            return cycle
        today = datetime.now(tz=UTC).date()
        return self.create_cycle(
            name=CYCLE7_NAME,
            starts_on=today,
            ends_on=today + timedelta(days=42),
            phase=CyclePhase.BUILDING,
            notes=(
                "Shape post-P7 backlog from DELIVERY_AND_GAPS (P8–P17); "
                "bet pitches in dependency order."
            ),
        )

    def _ensure_pitch_spec(
        self,
        *,
        external_id: str,
        title: str,
        problem: str,
        appetite: Appetite,
        solution_md: str,
        done_when_md: str,
        rabbit_holes_md: str | None = None,
        no_gos_md: str | None = None,
        horizon_code: str = "H1",
        refine_if_exists: bool = False,
    ) -> Pitch:
        existing = get_pitch_by_external_id(self.session, external_id)
        if existing is None:
            return self.create_pitch(
                external_id=external_id,
                title=title,
                problem=problem,
                appetite=appetite,
                horizon_code=horizon_code,
                solution_md=solution_md,
                rabbit_holes_md=rabbit_holes_md,
                no_gos_md=no_gos_md,
                done_when_md=done_when_md,
                status=PitchStatus.SHAPED,
            )
        if refine_if_exists and existing.status in (
            PitchStatus.SHAPED,
            PitchStatus.BET,
        ):
            return self.update_pitch(
                external_id,
                title=title,
                problem=problem,
                appetite=appetite,
                solution_md=solution_md,
                done_when_md=done_when_md,
                rabbit_holes_md=rabbit_holes_md,
                no_gos_md=no_gos_md,
                horizon_code=horizon_code,
            )
        return existing

    def ensure_post_p7_backlog_plan(self) -> None:
        """Idempotent P12–P20 multi-lang + Zoekt track: pitches, deps, seeded scopes."""
        if get_pitch_by_external_id(self.session, "P0") is None:
            return

        self.ensure_cycle7_post_p7()
        self.kill_pitch(
            "H3-barium",
            note="Barium removed from product plan; do not revive without new pitch.",
        )

        self._ensure_pitch_spec(
            external_id="P12",
            title="Zoekt operator hardening",
            problem=(
                "Zoekt MCP search/read_chunk works for local deploy but lacks a "
                "documented production-ish operator path and honest failure surfaces "
                "for missing/stale/unavailable index (harness HITL)."
            ),
            appetite=Appetite.SMALL_BATCH,
            solution_md=(
                "Harden Zoekt deploy and operator paths beyond local demo: runbook, "
                "health/rebuild, clearer not-indexed/Zoekt-down errors. "
                "Incremental indexing → P16; cross-repo/commit-aware search → P17."
            ),
            done_when_md=(
                "Documented operator path beyond local demo; failure surfaces usable "
                "by harness HITL; scale/incremental/cross-repo explicitly cut to P16/P17."
            ),
            rabbit_holes_md=(
                "Replacing Zoekt; building a second search stack; "
                "incremental/~1000-repo scale in this bet."
            ),
            no_gos_md=(
                "Incremental indexing (P16); cross-repo/commit-aware search (P17); "
                "R4/R5 language packs; changing path-tracer core heuristics."
            ),
            refine_if_exists=True,
        )
        self._ensure_pitch_spec(
            external_id="P13",
            title="Inventory / graph contract extensions",
            problem=(
                "INVENTORY_MCP, GRAPH_SCHEMA, INVENTORY_SCHEMA, and STAGE_IR defer "
                "list_imports, index-run history, eval metadata tools, "
                "IMPORTS/CONTAINS/ENTRY_REACHES, GDS, eval tables, numeric confidence, "
                "and JSON Schema files."
            ),
            appetite=Appetite.SMALL_BATCH,
            solution_md=(
                "Ship deferred contract extensions under suite/operator pressure: "
                "inventory tools/models, graph edge types as needed, schema/docs "
                "alignment; cut what appetite cannot hold."
            ),
            done_when_md=(
                "Deferred tools/edges chosen for this bet are implemented with tests "
                "and contract docs updated; remainder explicitly cut or left for later."
            ),
            rabbit_holes_md=(
                "Neo4j GDS enterprise features; full JSON Schema for every IR type "
                "without consumers."
            ),
            no_gos_md=(
                "Runtime enrichment without suite consumers; R4/R5 pinning; "
                "Zoekt scale work (P16/P17)."
            ),
        )
        self._ensure_pitch_spec(
            external_id="P14",
            title="Multi-lang H1 endgame plan + suite lock-in",
            problem=(
                "EVALUATION_CASES deferred R4/R5 without SHAs; old P14 scopes pinned "
                "cases without Java/TS/JS language packs on the conveyor; barium "
                "lingered as optional deferred work."
            ),
            appetite=Appetite.SMALL_BATCH,
            solution_md=(
                "Lock R4–R6 repos; reshape conveyor P14→P18→P19→P16→P17; kill "
                "H3-barium; seed P18/P19 scopes. Language implementation → P18/P19."
            ),
            done_when_md=(
                "R4–R6 pinned in EVALUATION_CASES; P18/P19 seeded; conveyor verified; "
                "H3-barium killed; DELIVERY_AND_GAPS and P14_MULTILANG_ENDGAME updated."
            ),
            rabbit_holes_md="Implementing language packs inside P14 planning bet.",
            no_gos_md=(
                "Java/TS/JS stage implementation (P18/P19); Zoekt scale (P16/P17); barium."
            ),
            refine_if_exists=True,
        )
        self._ensure_pitch_spec(
            external_id="P18",
            title="Java language pack + Spring RealWorld (R4)",
            problem=(
                "No Java tracer stages or eval dispatch; R4 Spring RealWorld is pinned "
                "but not suite-ready."
            ),
            appetite=Appetite.BIG_BATCH,
            solution_md=(
                "Ship stages/java (parse/extract/resolve), Spring entry/sink heuristics, "
                "R4 hand-labels, fixture slice, suite.yaml + repomagic-eval proof."
            ),
            done_when_md=(
                "R4 cases ready-for-scoring with fixtures and honest product proof path, "
                "or explicit cut with decision."
            ),
            rabbit_holes_md="Full Gradle/build dependency; every Spring variant.",
            no_gos_md="Barium; NestJS; TS/JS (P19); Zoekt scale (P16/P17).",
        )
        self._ensure_pitch_spec(
            external_id="P19",
            title="TypeScript/JavaScript pack + Express RealWorld (R5/R6)",
            problem=(
                "No TS/JS tracer stages; R5 TS and R6 classic JS pins exist but no "
                "hand-labels, fixtures, or name-collision case."
            ),
            appetite=Appetite.BIG_BATCH,
            solution_md=(
                "One TS/JS pipeline (tree-sitter-typescript for .ts/.js); Express/Prisma "
                "and classic Express heuristics; R5/R6 labels; name-collision case; "
                "fixtures + repomagic-eval proof."
            ),
            done_when_md=(
                "R5/R6 cases ready-for-scoring including name-collision pressure, with "
                "fixtures and scoring, or explicit cut with decision."
            ),
            rabbit_holes_md="NestJS RealWorld; separate grammars per file extension without need.",
            no_gos_md="Barium; Java (P18); Zoekt scale (P16/P17).",
        )
        self._ensure_pitch_spec(
            external_id="P16",
            title="Incremental Zoekt indexing",
            problem=(
                "Operator Zoekt path fully rebuilds shards via one-shot zoekt-index; "
                "no incremental update on ordinary file changes toward multi-repo "
                "operability."
            ),
            appetite=Appetite.SMALL_BATCH,
            solution_md=(
                "Design and ship a cheap reindex/incremental path so ordinary file "
                "changes update Zoekt without full multi-repo rebuild."
            ),
            done_when_md=(
                "Ordinary file changes update Zoekt without full multi-repo rebuild, "
                "or explicit cut with decision."
            ),
            rabbit_holes_md="Replacing Zoekt; second search stack; ~1000-repo benchmark theater.",
            no_gos_md=(
                "Cross-repo/commit-aware product features (P17); path-tracer heuristics."
            ),
            refine_if_exists=True,
        )
        self._ensure_pitch_spec(
            external_id="P17",
            title="Zoekt cross-repo search",
            problem=(
                "MCP search is single-repo (repo:…$ pin); suite/operator pressure "
                "needs searching multiple indexed repos in one call."
            ),
            appetite=Appetite.SMALL_BATCH,
            solution_md=(
                "Extend Zoekt MCP contract and query layer for multi-repo search "
                "(repo XOR repos; SearchHit.repo). See docs/P17_ZOEKT_CROSS_REPO.md."
            ),
            done_when_md=(
                "Cross-repo search shipped with tests and contract docs "
                "(scopes 849–852 pattern)."
            ),
            rabbit_holes_md="Replacing Zoekt; fake commit awareness via HEAD meta stamps.",
            no_gos_md=(
                "Commit-aware search (→ P20); zoekt-git-index; incremental indexing "
                "(P16); path-tracer heuristics; search-all-indexed with no repo list."
            ),
            refine_if_exists=True,
        )
        # Deferred: commit-aware needs git indexer + git-backed read_chunk (not H1 conveyor).
        self._ensure_pitch_spec(
            external_id="P20",
            title="Zoekt commit-aware search",
            problem=(
                "Tree zoekt-index has no revision/commit; agents cannot search or "
                "read at a historical SHA without a git-backed index path."
            ),
            appetite=Appetite.BIG_BATCH,
            horizon_code="H2",
            solution_md=(
                "When pressure demands: zoekt-git-index (or equivalent), commit/"
                "revision on MCP search contract, and git-backed read_chunk so "
                "search hits and reads stay revision-consistent."
            ),
            done_when_md=(
                "Commit/revision-aware search + matching read_chunk shipped with "
                "tests and contract docs, or explicitly cut/killed."
            ),
            rabbit_holes_md=(
                "Replacing Zoekt; stamping HEAD SHA in meta without searchable history; "
                "search↔read revision skew."
            ),
            no_gos_md=(
                "Cross-repo search (P17); incremental tree reindex (P16); "
                "path-tracer heuristics."
            ),
            refine_if_exists=True,
        )

        # Single-next conveyor: P12 → P13 → P14 → P18 → P19 → P16 → P17
        # P20 is H2 shaped (not on conveyor) until betting table places it.
        desired_edges = (
            ("P13", "P12"),
            ("P14", "P13"),
            ("P18", "P14"),
            ("P19", "P18"),
            ("P16", "P19"),
            ("P17", "P16"),
            ("P20", "P17"),
        )
        # Drop obsolete edges that would fork next.
        obsolete = (
            ("P16", "P12"),
            ("P17", "P12"),
            ("P17", "P14"),
            ("P16", "P14"),
            ("P18", "P13"),
            ("P19", "P14"),
            ("P19", "P13"),
            ("P16", "P18"),
        )
        for pitch_id, depends_on in obsolete:
            self.remove_pitch_dependency(pitch_id, depends_on)
        for pitch_id, depends_on in desired_edges:
            self.add_pitch_dependency(pitch_id, depends_on)

        # Keep P12 ← P11/P15 if those pitches exist (evidence/harness maturity).
        for depends_on in ("P11", "P15"):
            if get_pitch_by_external_id(self.session, depends_on) is not None:
                self.add_pitch_dependency("P12", depends_on)

        self._ensure_post_p7_scopes()
        self._ensure_p20_scopes()

    def _ensure_post_p7_scopes(self) -> None:
        """Seed STOPPED (or preserve IN_PROGRESS) scopes for P12–P19 on cycle-7."""
        cycle_name = CYCLE7_NAME
        if self.session.scalar(select(Cycle).where(Cycle.name == cycle_name)) is None:
            return

        obsolete_p14_scope_names = (
            "Pin R4/R5/name-collision suite cases",
            "Fixtures and scoring hooks for chosen cases",
            "Prove suite-ready scores",
            "Docs closeout for P14",
        )
        p14 = get_pitch_by_external_id(self.session, "P14")
        if p14 is not None and p14.status != PitchStatus.DONE:
            for scope in self.list_scopes_for_pitch("P14"):
                if scope.name in obsolete_p14_scope_names and scope.status not in (
                    ScopeStatus.DONE,
                    ScopeStatus.CUT,
                ):
                    self.cut_scope(
                        scope.id,
                        note="Superseded by multi-lang endgame planning scopes (P14 reshape).",
                    )

        scope_sets: dict[str, list[tuple[str, int, str]]] = {
            "P12": [
                (
                    "Write P12_ZOEKT_HARDENING contract",
                    1,
                    "docs/P12_ZOEKT_HARDENING.md: problem, appetite, cuts to P16/P17, done-when.",
                ),
                (
                    "Operator runbook for Zoekt",
                    2,
                    "Document compose/index/ingest/health/rebuild; align README, "
                    "CONFIGURATION.md, INGEST_CLI.md.",
                ),
                (
                    "Zoekt failure surfaces for HITL",
                    3,
                    "Clear not-indexed / Zoekt-down / index-error behavior with tests; "
                    "usable by harness zoekt HITL.",
                ),
                (
                    "Light hardening code only as needed",
                    4,
                    "Only code required for operator path + failure surfaces; "
                    "no incremental/cross-repo.",
                ),
                (
                    "Docs closeout P12 vs P16/P17",
                    5,
                    "ARCHITECTURE, MVP, ZOEKT_MCP_CONTRACT Later → P12 shipped; "
                    "scale → P16/P17.",
                ),
                (
                    "Decision record + ship P12",
                    6,
                    "Record scale re-cut; verify scope list done and next leaves P12.",
                ),
            ],
            "P13": [
                (
                    "Write inventory/graph extension contract",
                    1,
                    "Choose deferred tools/edges for this bet; document cuts (GDS, JSON Schema sprawl).",
                ),
                (
                    "Implement chosen inventory/graph extensions",
                    2,
                    "Models/tools/schema as specified in contract.",
                ),
                (
                    "Tests for P13 extensions",
                    3,
                    "Unit/integration proofs for shipped extensions.",
                ),
                (
                    "Docs closeout for P13",
                    4,
                    "Update INVENTORY_*/GRAPH_SCHEMA/STAGE_IR pointers; remainder cut.",
                ),
            ],
            "P14": [
                (
                    "Lock R4–R6 repos in EVALUATION_CASES",
                    1,
                    "Pin SHAs for Java R4, TS R5, JS R6; candidate case IDs; suite 0.3.0.",
                ),
                (
                    "Reshape Shape Up conveyor (P18/P19 + edges)",
                    2,
                    "Seed P18/P19 pitches and scopes; P14→P18→P19→P16→P17 deps.",
                ),
                (
                    "Kill H3-barium and strip planned references",
                    3,
                    "Kill pitch; remove barium from MVP/CHARTER deferred tables.",
                ),
                (
                    "Docs closeout for P14 endgame plan",
                    4,
                    "DELIVERY_AND_GAPS, P14_MULTILANG_ENDGAME, AGENT_NOTES/SHAPEUP conveyor.",
                ),
            ],
            "P18": [
                (
                    "Java parse/extract/resolve pipeline + dispatch",
                    1,
                    "stages/java; LanguageId; collect/loader/ingest/eval dispatch.",
                ),
                (
                    "Spring entry/sink heuristics + R4 hand-labels",
                    2,
                    "labels.py; hand-walk r4-http-create-article-db and r4-http-login-db at pin.",
                ),
                (
                    "R4 fixture slice + suite.yaml + READY_CASE_IDS",
                    3,
                    "Java declared field-type resolve; eval/fixtures/r4-spring-slice; "
                    "suite.yaml + READY_CASE_IDS; R4 cases hit under repomagic-eval.",
                ),
                (
                    "Product proof + docs for P18",
                    4,
                    "Spring constructor/FieldBinding wiring (wiring.py); MCP query_path + "
                    "Neo4j product proofs; ENTRY_SINK, EVALUATION_CASES matrix, STAGE_IR, P11 map.",
                ),
            ],
            "P19": [
                (
                    "TS/JS pipeline + dispatch",
                    1,
                    "stages/typescript; .ts/.js; collect/loader/ingest/eval dispatch.",
                ),
                (
                    "Express heuristics + R5/R6 hand-labels",
                    2,
                    "Express/Prisma + classic Express; r5-name-collision-guard case.",
                ),
                (
                    "R5/R6 fixtures + suite wiring",
                    3,
                    "eval/fixtures; suite.yaml; READY_CASE_IDS for R5/R6.",
                ),
                (
                    "Product proof + docs closeout for P19",
                    4,
                    "repomagic-eval; EVALUATION_CASES coverage matrix name-collision column.",
                ),
            ],
            "P16": [
                (
                    "Incremental Zoekt design note",
                    1,
                    "Document cheap reindex/incremental approach and non-goals.",
                ),
                (
                    "Implement incremental/cheap reindex path",
                    2,
                    "Ordinary file changes update Zoekt without full multi-repo rebuild.",
                ),
                (
                    "Proof tests for incremental index",
                    3,
                    "Automated proof of update-without-full-rebuild (or honest cut).",
                ),
                (
                    "Docs closeout for P16",
                    4,
                    "INGEST/ZOEKT/ARCHITECTURE pointers; ship or cut with decision.",
                ),
            ],
            "P17": [
                (
                    "Zoekt contract delta for cross-repo/commit-aware",
                    1,
                    "Update ZOEKT_MCP_CONTRACT + Pydantic for cross-repo "
                    "(repo XOR repos, SearchHit.repo); commit-aware cut → P20.",
                ),
                (
                    "Multi-repo query layer + MCP wiring",
                    2,
                    "Implement repos search: (repo:a$ or repo:b$), resolve/"
                    "indexed checks for each handle (strict errors), plumb Zoekt "
                    "Repository → SearchHit.repo, wire MCP search for optional "
                    "repos. No commit/revision meta.",
                ),
                (
                    "Integration proofs for multi-repo search",
                    3,
                    "Live proof: one search across two indexed fixtures returns "
                    "hits with correct SearchHit.repo; single-repo path unchanged; "
                    "strict not_indexed/repo_not_found for bad members of repos.",
                ),
                (
                    "Docs closeout for P17 cross-repo",
                    4,
                    "Mark P17 shipped in ARCHITECTURE/MVP/CHARTER/"
                    "DELIVERY_AND_GAPS/ZOEKT; point commit-aware → P20; "
                    "P17_ZOEKT_CROSS_REPO.md done-when.",
                ),
            ],
        }

        obsolete_p17_scope_names = (
            "Index meta + query layer changes",
            "Tests for P17 search features",
            "Docs closeout for P17",
        )
        p17 = get_pitch_by_external_id(self.session, "P17")
        if p17 is not None and p17.status != PitchStatus.DONE:
            for scope in self.list_scopes_for_pitch("P17"):
                if scope.name in obsolete_p17_scope_names and scope.status not in (
                    ScopeStatus.DONE,
                    ScopeStatus.CUT,
                ):
                    self.cut_scope(
                        scope.id,
                        note=(
                            "Superseded by P17 reshape: cross-repo only; "
                            "commit-aware deferred to P20."
                        ),
                    )

        for pitch_id, scopes in scope_sets.items():
            if get_pitch_by_external_id(self.session, pitch_id) is None:
                continue
            pitch = get_pitch_by_external_id(self.session, pitch_id)
            assert pitch is not None
            # Do not re-seed scopes onto shipped/done pitches.
            if pitch.status == PitchStatus.DONE:
                continue
            for name, order, description in scopes:
                scope = self.add_scope_on_cycle(
                    pitch_external_id=pitch_id,
                    cycle_name=cycle_name,
                    name=name,
                    description=description,
                    sort_order=order,
                    circuit_breaker=CircuitBreaker.STOPPED,
                )
                if scope.description != description:
                    scope.description = description
                if scope.sort_order != order:
                    scope.sort_order = order
        self.session.flush()

    def _ensure_p20_scopes(self) -> None:
        """Seed scopes for P20 on cycle-8 (commit-aware Zoekt)."""
        cycle_name = CYCLE8_NAME
        if self.session.scalar(select(Cycle).where(Cycle.name == cycle_name)) is None:
            return
        pitch = get_pitch_by_external_id(self.session, "P20")
        if pitch is None or pitch.status == PitchStatus.DONE:
            return
        p20_scopes = (
            (
                "P20 design note + Zoekt MCP contract delta",
                1,
                "docs/P20_ZOEKT_COMMIT_AWARE.md + revision fields in "
                "zoekt_contract.py and ZOEKT_MCP_CONTRACT.md; schemas exported.",
            ),
            (
                "Git-backed Zoekt indexer",
                2,
                "index_repo runs zoekt-git-index for git checkouts; ingest "
                "path works; index invocation tests.",
            ),
            (
                "Query layer + MCP wiring",
                3,
                "build_zoekt_query/query_search honor revision; git-backed "
                "query_read_chunk; MCP handlers wired.",
            ),
            (
                "Live revision-consistency proof",
                4,
                "Soft-skip live test: index at SHA A, search+read at A "
                "succeed; working-tree drift does not poison read.",
            ),
            (
                "Docs closeout",
                5,
                "ARCHITECTURE/MVP/CHARTER/DELIVERY_AND_GAPS/INGEST_CLI/P17 "
                "pointers; bet shipped.",
            ),
        )
        for name, order, description in p20_scopes:
            scope = self.add_scope_on_cycle(
                pitch_external_id="P20",
                cycle_name=cycle_name,
                name=name,
                description=description,
                sort_order=order,
                circuit_breaker=CircuitBreaker.STOPPED,
            )
            if scope.description != description:
                scope.description = description
            if scope.sort_order != order:
                scope.sort_order = order
        self.session.flush()

    def ensure_cycle9_post_p20(self) -> Cycle:
        """Idempotent cycle-9 for post-P20 backlog bets."""
        cycle = self.session.scalar(select(Cycle).where(Cycle.name == CYCLE9_NAME))
        if cycle is not None:
            return cycle
        today = datetime.now(tz=UTC).date()
        return self.create_cycle(
            name=CYCLE9_NAME,
            starts_on=today,
            ends_on=today + timedelta(days=42),
            phase=CyclePhase.SHAPING,
            notes=(
                "Shape post-P20 backlog from DELIVERY_AND_GAPS (P21–P23); "
                "bet pitches in dependency order."
            ),
        )

    def _close_p20_cycle_if_shipped(self) -> None:
        """Close cycle-8 when P20 is done (cool-down hygiene)."""
        p20 = get_pitch_by_external_id(self.session, "P20")
        if p20 is None or p20.status != PitchStatus.DONE:
            return
        cycle8 = self.session.scalar(select(Cycle).where(Cycle.name == CYCLE8_NAME))
        if cycle8 is not None and cycle8.phase != CyclePhase.CLOSED:
            self.set_cycle_phase(CYCLE8_NAME, CyclePhase.CLOSED)

    def ensure_post_p20_backlog_plan(self) -> None:
        """Idempotent P21–P23 post-P20 track: pitches, deps, seeded scopes."""
        if get_pitch_by_external_id(self.session, "P0") is None:
            return
        p20 = get_pitch_by_external_id(self.session, "P20")
        if p20 is None or p20.status != PitchStatus.DONE:
            return

        self._close_p20_cycle_if_shipped()
        self.ensure_cycle9_post_p20()

        self._ensure_pitch_spec(
            external_id="P21",
            title="Neo4j :IMPORTS graph edges",
            problem=(
                "P13 shipped inventory import facts but cut Neo4j :IMPORTS / "
                ":CONTAINS / :ENTRY_REACHES; structure queries cannot traverse "
                "import relationships in the graph store."
            ),
            appetite=Appetite.SMALL_BATCH,
            solution_md=(
                "Ship Neo4j :IMPORTS from existing extract/inventory facts; "
                "writers + query/MCP surface as needed. "
                ":CONTAINS / :ENTRY_REACHES and numeric confidence → cut or defer."
            ),
            done_when_md=(
                ":IMPORTS edges written on ingest with tests; graph/query proof; "
                "GRAPH_SCHEMA and contract docs updated; cuts recorded."
            ),
            rabbit_holes_md=(
                "Neo4j GDS analytics; full :CONTAINS / :ENTRY_REACHES sprawl; "
                "numeric confidence without suite consumers."
            ),
            no_gos_md=(
                "GDS; numeric confidence; Labeler fleet (P22); NestJS pack (P23); "
                "barium (killed)."
            ),
        )
        self._ensure_pitch_spec(
            external_id="P22",
            title="Dev harness Labeler fleet",
            problem=(
                "P15 cut automated Labeler at scale; suite labels stay human/HITL "
                "only with no Cursor specialist role or typed artifacts for "
                "labeling workflow."
            ),
            appetite=Appetite.SMALL_BATCH,
            solution_md=(
                "Add automated Labeler role to dev harness: Cursor rule, typed "
                "artifacts, suite-label workflow, dry-run proof via "
                "repomagic-harness validate."
            ),
            done_when_md=(
                "Labeler harness role + artifacts shipped; validate passes on "
                "example; DEV_HARNESS_LOOP and AGENT_NOTES updated."
            ),
            rabbit_holes_md=(
                "LLM auto-patch of Extract/Resolve; product multi-agent answers; "
                "Labeler fleet at enterprise scale."
            ),
            no_gos_md=(
                "LLM auto-patch of Extract/Resolve; product multi-agent answers; "
                "NestJS pack (P23); barium (killed)."
            ),
        )
        self._ensure_pitch_spec(
            external_id="P23",
            title="NestJS RealWorld language pack (R7)",
            problem=(
                "H1 conveyor covers Go/Python/Java/TS/JS but not NestJS; "
                "no R7 suite slot or path-fidelity proof for NestJS RealWorld."
            ),
            appetite=Appetite.BIG_BATCH,
            solution_md=(
                "Pin NestJS RealWorld repo+SHA (R7); NestJS parse/extract/resolve "
                "+ entry/sink heuristics; fixture slice; suite wiring; "
                "in-memory + Neo4j path proof."
            ),
            done_when_md=(
                "R7 cases ready-for-scoring with fixtures and honest product proof "
                "path, or explicit cut with decision."
            ),
            rabbit_holes_md=(
                "Extra frameworks beyond NestJS; equal depth on all languages day one; "
                "full monorepo build dependency."
            ),
            no_gos_md=(
                "Barium; extra RealWorld variants; Zoekt scale; "
                "changing core path-tracer heuristics for other langs."
            ),
        )

        desired_edges = (
            ("P21", "P20"),
            ("P22", "P21"),
            ("P23", "P22"),
        )
        for pitch_id, depends_on in desired_edges:
            self.add_pitch_dependency(pitch_id, depends_on)

        self._ensure_post_p20_scopes()
        for pitch_id in ("P21", "P22", "P23"):
            pitch = get_pitch_by_external_id(self.session, pitch_id)
            if pitch is None or pitch.status == PitchStatus.DONE:
                continue
            self.ensure_bet_on_cycle(
                pitch_external_id=pitch_id,
                cycle_name=CYCLE9_NAME,
                circuit_breaker=CircuitBreaker.STOPPED,
                notes=f"Post-P20 conveyor; scoped on {CYCLE9_NAME}",
            )

    def _ensure_post_p20_scopes(self) -> None:
        """Seed STOPPED scopes for P21–P23 on cycle-9."""
        cycle_name = CYCLE9_NAME
        if self.session.scalar(select(Cycle).where(Cycle.name == cycle_name)) is None:
            return

        scope_sets: dict[str, list[tuple[str, int, str]]] = {
            "P21": [
                (
                    "P21 design note + GRAPH_SCHEMA delta",
                    1,
                    "docs/P21_GRAPH_IMPORTS.md + GRAPH_SCHEMA/contract delta; "
                    "appetite cuts for :CONTAINS/:ENTRY_REACHES/GDS.",
                ),
                (
                    "Neo4j :IMPORTS writers from ingest facts",
                    2,
                    "Write :IMPORTS edges from existing extract/inventory facts "
                    "during ingest; structure writer tests.",
                ),
                (
                    "Graph query + MCP proof",
                    3,
                    "Query layer or MCP surface proving :IMPORTS traversal; "
                    "integration tests.",
                ),
                (
                    "Docs closeout P21",
                    4,
                    "DELIVERY_AND_GAPS, ARCHITECTURE, CHARTER, GRAPH_SCHEMA "
                    "pointers; bet shipped.",
                ),
            ],
            "P22": [
                (
                    "Labeler harness design note",
                    1,
                    "DEV_HARNESS_LOOP.md delta: Labeler role, artifacts, "
                    "suite-label workflow, cuts from P15.",
                ),
                (
                    "Cursor Labeler rule + artifact schema",
                    2,
                    "harness-labeler.mdc + label.json schema; align with "
                    "repomagic-harness validate.",
                ),
                (
                    "Dry-run validate path",
                    3,
                    "Example harness run demonstrating Labeler stop; "
                    "validate passes.",
                ),
                (
                    "Docs closeout P22",
                    4,
                    "AGENT_NOTES, DEV_HARNESS_LOOP, ARCHITECTURE pointers; "
                    "bet shipped.",
                ),
            ],
            "P23": [
                (
                    "Pin R7 NestJS repo + design note",
                    1,
                    "EVALUATION_CASES R7 slot + docs/P23_NESTJS_PATH_FIDELITY.md; "
                    "repo SHA lock.",
                ),
                (
                    "NestJS parse/extract/resolve + heuristics",
                    2,
                    "NestJS stages: parse/extract/resolve; entry/sink heuristics "
                    "for NestJS RealWorld patterns.",
                ),
                (
                    "Fixture slice + suite wiring",
                    3,
                    "r7-nestjs-slice fixture; suite.yaml cases; "
                    "repomagic-eval hooks.",
                ),
                (
                    "In-memory + Neo4j path proof",
                    4,
                    "MCP path hit+clean in-memory and via Neo4j after ingest "
                    "on r7-nestjs-slice.",
                ),
                (
                    "Docs closeout P23",
                    5,
                    "DELIVERY_AND_GAPS, MVP, CHARTER, language matrix; "
                    "bet shipped.",
                ),
            ],
        }

        for pitch_id, scopes in scope_sets.items():
            if get_pitch_by_external_id(self.session, pitch_id) is None:
                continue
            pitch = get_pitch_by_external_id(self.session, pitch_id)
            assert pitch is not None
            if pitch.status == PitchStatus.DONE:
                continue
            for name, order, description in scopes:
                scope = self.add_scope_on_cycle(
                    pitch_external_id=pitch_id,
                    cycle_name=cycle_name,
                    name=name,
                    description=description,
                    sort_order=order,
                    circuit_breaker=CircuitBreaker.STOPPED,
                )
                if scope.description != description:
                    scope.description = description
                if scope.sort_order != order:
                    scope.sort_order = order
        self.session.flush()

    def apply_plan_audit(self) -> None:
        """Apply post-audit corrections to pitches, cycles, bets, and scopes."""
        if self.session.scalar(
            select(DecisionLog).where(DecisionLog.kind == "plan_audit_applied")
        ):
            self.ensure_default_pitch_dependencies()
            self.close_ephemeral_test_cycles()
            return

        p0 = get_pitch_by_external_id(self.session, "P0")
        if p0 is None:
            self.ensure_default_pitch_dependencies()
            self.close_ephemeral_test_cycles()
            return

        for scope in self.list_scopes_for_pitch("P0"):
            if scope.status != ScopeStatus.DONE:
                self.mark_scope_done(scope.id, note="Completed during plan audit.")

        config_scope = self.add_scope_on_cycle(
            pitch_external_id="P0",
            cycle_name="cycle-0-substrate",
            name=".env-first configuration",
            description="pydantic-settings, CONFIGURATION.md, agent rule.",
            sort_order=5,
            status=ScopeStatus.DONE,
            circuit_breaker=CircuitBreaker.IN_PROGRESS,
        )
        if config_scope.status != ScopeStatus.DONE:
            self.mark_scope_done(config_scope.id, note="Configuration strategy shipped.")

        self.ship_bet(
            "P0",
            note="Substrate shipped: Docker, shapeup schema, CLI, config, seeded plan.",
        )
        self.set_cycle_phase("cycle-0-substrate", CyclePhase.COOLDOWN)

        self.unbet_pitch(
            "P1",
            notes="Unbet until cycle-1 enters building (Shape Up betting table).",
        )
        self.unbet_pitch(
            "P2",
            notes="Unbet until cycle-1 enters building (Shape Up betting table).",
        )

        self.update_pitch(
            "P2",
            title="MVP wedge + docs alignment",
            solution_md=(
                "Write MVP.md (wedge, kill criteria, deferrals). "
                "Reorganize docs index; add charter/architecture wedge notes; "
                "refresh docs/README status."
            ),
            done_when_md=(
                "MVP.md merged; docs/README sectioned; charter + architecture "
                "include current H1 wedge; planning SoT points to Shape Up CLI."
            ),
        )

        self.update_pitch(
            "H2-dual-store",
            solution_md=(
                "Postgres inventory schema + graph store per ARCHITECTURE.md. "
                "Zoekt MCP product surface. Optional barium enrichment."
            ),
        )

        cycle1 = "cycle-1-eval-mvp"
        p1_scopes = [
            ("Pin R1-R3 commit SHAs", 1),
            ("Hand-label >=8 cases", 2),
            ("Same-file control fixture", 3),
            ("Name-collision or documented deferral", 4),
            ("Agent-behavior eval protocol", 5),
            ("Suite version bump + readiness checklist", 6),
        ]
        for name, order in p1_scopes:
            self.add_scope_on_cycle(
                pitch_external_id="P1",
                cycle_name=cycle1,
                name=name,
                sort_order=order,
            )

        p2_scopes = [
            ("Write MVP.md", 1),
            ("Reorganize docs/README sections", 2),
            ("Charter + architecture wedge notes", 3),
            ("Refresh docs/README status", 4),
        ]
        for name, order in p2_scopes:
            self.add_scope_on_cycle(
                pitch_external_id="P2",
                cycle_name=cycle1,
                name=name,
                sort_order=order,
            )

        cycle2 = "cycle-2-tracer-shaping"
        if self.session.scalar(select(Cycle).where(Cycle.name == cycle2)) is None:
            today = datetime.now(tz=UTC).date()
            self.create_cycle(
                name=cycle2,
                starts_on=today + timedelta(days=14),
                ends_on=today + timedelta(days=49),
                phase=CyclePhase.SHAPING,
                notes="Shaping thin Go tracer (P3) before build cycle.",
            )

        p3_shaping_scopes = [
            ("MCP tool contract sketch", 1),
            ("Entry/sink discovery model", 2),
            ("Stage IR / extract type sketch", 3),
            ("Parse/extract/resolve stub interfaces", 4),
            ("Same-file control green", 5),
            ("Import-aware cross-package edges on R2", 6),
            ("Entry + DB sink labels", 7),
            ("MCP path tool with confident vs hypothesis", 8),
        ]
        for name, order in p3_shaping_scopes:
            self.add_scope_on_cycle(
                pitch_external_id="P3",
                cycle_name=cycle2,
                name=name,
                sort_order=order,
            )
        self.ensure_p3_tracer_scopes()

        cycle1_row = self.session.scalar(select(Cycle).where(Cycle.name == cycle1))
        if cycle1_row:
            self.record_decision(
                subject_type="cycle",
                subject_id=cycle1_row.id,
                kind="betting_table_plan",
                body_md=(
                    "Cycle-1 building table: bet P1 + P2 in parallel when cycle enters "
                    "building. Then shape P3 in cycle-2-tracer-shaping. Bet P3 only after "
                    "P1+P2 ship. P4 after P3 Go path fidelity."
                ),
            )

        self.record_decision(
            subject_type="project",
            subject_id=0,
            kind="plan_audit_applied",
            body_md="Applied plan audit: P0 shipped, P1/P2 reshaped with scopes, P2 expanded, P3 shaping scopes added.",
        )

        for scope in self.list_scopes_for_pitch("P2"):
            if scope.status != ScopeStatus.DONE:
                self.mark_scope_done(scope.id, note="Docs alignment shipped with plan audit.")

        self.ensure_default_pitch_dependencies()
        self.close_ephemeral_test_cycles()

    def seed_repomagic_plan(self) -> None:
        """Seed cycles, pitches, bets, and scopes for the repomagic project."""
        existing = self.session.scalar(select(Pitch).where(Pitch.external_id == "P0"))
        if existing:
            self.ensure_default_pitch_dependencies()
            self.close_ephemeral_test_cycles()
            return

        today = datetime.now(tz=UTC).date()
        cycle0 = self.create_cycle(
            name="cycle-0-substrate",
            starts_on=today - timedelta(days=2),
            ends_on=today + timedelta(days=5),
            phase=CyclePhase.BUILDING,
            notes="Shape Up tracking substrate and initial project plan.",
        )

        cycle1 = self.create_cycle(
            name="cycle-1-eval-mvp",
            starts_on=today + timedelta(days=6),
            ends_on=today + timedelta(days=13),
            phase=CyclePhase.SHAPING,
            notes="Next betting table: eval suite + MVP wedge doc.",
        )

        pitches = [
            {
                "external_id": "P0",
                "title": "Tracking substrate",
                "problem": "Need Docker Postgres, shapeup schema, planning module, and seeded plan.",
                "appetite": Appetite.SMALL_BATCH,
                "horizon_code": "H1",
                "solution_md": "Docker compose, Alembic 3NF schema, Python module + CLI, seed P0-P4.",
                "done_when_md": "`repomagic-shapeup status` and `next` work against live Postgres.",
                "status": PitchStatus.BET,
            },
            {
                "external_id": "P1",
                "title": "Eval suite ready-for-scoring",
                "problem": "Evaluation cases are candidates without pinned SHAs or hand labels.",
                "appetite": Appetite.SMALL_BATCH,
                "horizon_code": "H1",
                "solution_md": "Pin R1-R3, hand-label >=8 cases, control + name-collision or deferral.",
                "done_when_md": "suite_version bumped; EVALUATION_CASES checklist complete for R1-R3.",
                "rabbit_holes_md": "Hand-walking framework paths takes longer than expected.",
            },
            {
                "external_id": "P2",
                "title": "MVP wedge + docs alignment",
                "problem": "Scope creep risk without explicit wedge, kill criteria, and aligned docs.",
                "appetite": Appetite.SMALL_BATCH,
                "horizon_code": "H1",
                "solution_md": (
                    "Write MVP.md; reorganize docs index; charter/architecture wedge notes; "
                    "refresh docs/README status."
                ),
                "done_when_md": (
                    "MVP.md merged; docs/README sectioned; charter + architecture include "
                    "current H1 wedge; planning SoT points to Shape Up CLI."
                ),
            },
            {
                "external_id": "P3",
                "title": "Thin path tracer v0 (Go first)",
                "problem": "Need minimal parse→extract→resolve→MCP path answers before dual-store.",
                "appetite": Appetite.BIG_BATCH,
                "horizon_code": "H1",
                "solution_md": "Import-aware resolve, persist, MCP path/callers with confidence; R2/R3 first.",
                "done_when_md": "Go HTTP→DB case hit+clean or honest unresolved; no dual-store requirement.",
                "no_gos_md": "Postgres product inventory schema, Zoekt, barium until suite pressure demands.",
                "rabbit_holes_md": "Framework entry/sink modeling; false high-confidence edges.",
            },
            {
                "external_id": "P4",
                "title": "FastAPI framework pack",
                "problem": "R1 FastAPI paths need framework-aware resolution after Go wedge.",
                "appetite": Appetite.SMALL_BATCH,
                "horizon_code": "H1",
                "solution_md": "Framework patterns for R1 login/create paths.",
                "done_when_md": "R1 cases move without high-confidence false edges.",
            },
            {
                "external_id": "H2-dual-store",
                "title": "Dual store completion",
                "problem": "Product inventory + graph stores after path fidelity proves out.",
                "appetite": Appetite.BIG_BATCH,
                "horizon_code": "H2",
                "solution_md": (
                    "Postgres inventory schema + graph store per ARCHITECTURE.md. "
                    "Zoekt MCP product surface. Optional barium enrichment."
                ),
                "done_when_md": "Only bet after P3 shows Go path fidelity.",
            },
            {
                "external_id": "H3-vision",
                "title": "Trusted local MCP path tracer",
                "problem": "Agents need trustworthy HTTP→DB/config path answers on real repos.",
                "appetite": Appetite.BIG_BATCH,
                "horizon_code": "H3",
                "solution_md": "Eval-driven, pivot-friendly program graph with honest confidence.",
                "done_when_md": "Senior engineer trust on evaluation suite as primary exploration tool.",
            },
        ]

        created: dict[str, Pitch] = {}
        for data in pitches:
            pitch_data = dict(data)
            status = pitch_data.pop("status", PitchStatus.SHAPED)
            pitch = self.create_pitch(**pitch_data, status=status)
            created[pitch.external_id or ""] = pitch

        bet_p0 = self.place_bet(pitch_external_id="P0", cycle_name=cycle0.name)
        self.add_scope(
            pitch_external_id="P0",
            name="Docker Postgres",
            description="docker/compose.yml and healthcheck.",
            sort_order=1,
            status=ScopeStatus.DONE,
        )
        self.add_scope(
            pitch_external_id="P0",
            name="shapeup schema + Alembic",
            description="3NF shapeup schema and initial migration.",
            sort_order=2,
            status=ScopeStatus.DOWNHILL,
        )
        self.add_scope(
            pitch_external_id="P0",
            name="Planning module + CLI",
            description="repomagic.shapeup service and Typer CLI.",
            sort_order=3,
            status=ScopeStatus.DOWNHILL,
        )
        self.add_scope(
            pitch_external_id="P0",
            name="Seed project plan",
            description="P0-P4 pitches, bets, scopes in DB.",
            sort_order=4,
            status=ScopeStatus.UNSTARTED,
        )
        self.add_scope(
            pitch_external_id="P0",
            name=".env-first configuration",
            description="pydantic-settings, CONFIGURATION.md, agent rule.",
            sort_order=5,
            status=ScopeStatus.UNSTARTED,
        )

        cycle1_name = "cycle-1-eval-mvp"
        p1_scopes = [
            ("Pin R1-R3 commit SHAs", 1),
            ("Hand-label >=8 cases", 2),
            ("Same-file control fixture", 3),
            ("Name-collision or documented deferral", 4),
            ("Agent-behavior eval protocol", 5),
            ("Suite version bump + readiness checklist", 6),
        ]
        for name, order in p1_scopes:
            self.add_scope_on_cycle(
                pitch_external_id="P1", cycle_name=cycle1_name, name=name, sort_order=order
            )

        p2_scopes = [
            ("Write MVP.md", 1),
            ("Reorganize docs/README sections", 2),
            ("Charter + architecture wedge notes", 3),
            ("Refresh docs/README status", 4),
        ]
        for name, order in p2_scopes:
            self.add_scope_on_cycle(
                pitch_external_id="P2", cycle_name=cycle1_name, name=name, sort_order=order
            )

        cycle2 = "cycle-2-tracer-shaping"
        self.create_cycle(
            name=cycle2,
            starts_on=today + timedelta(days=14),
            ends_on=today + timedelta(days=49),
            phase=CyclePhase.SHAPING,
            notes="Shaping thin Go tracer (P3) before build cycle.",
        )
        p3_shaping_scopes = [
            ("MCP tool contract sketch", 1),
            ("Entry/sink discovery model", 2),
            ("Stage IR / extract type sketch", 3),
            ("Parse/extract/resolve stub interfaces", 4),
            ("Same-file control green", 5),
            ("Import-aware cross-package edges on R2", 6),
            ("Entry + DB sink labels", 7),
            ("MCP path tool with confident vs hypothesis", 8),
        ]
        for name, order in p3_shaping_scopes:
            self.add_scope_on_cycle(
                pitch_external_id="P3", cycle_name=cycle2, name=name, sort_order=order
            )
        self.ensure_p3_tracer_scopes()

        p3 = created["P3"]
        p3.solution_md = (p3.solution_md or "") + (
            "\n\nBuild scopes (bet P3 after P1+P2):\n"
            "- Cut if needed: config sinks, incremental index, second language"
        )

        self.record_decision(
            subject_type="cycle",
            subject_id=cycle1.id,
            kind="betting_table_plan",
            body_md=(
                "Cycle-1 building table: bet P1 + P2 in parallel when cycle enters "
                "building. Then shape P3 in cycle-2-tracer-shaping. Bet P3 only after "
                "P1+P2 ship. P4 after P3 Go path fidelity. "
                "Do not bet Postgres inventory / Zoekt / barium until P3 suite pressure."
            ),
        )

        self.ensure_default_pitch_dependencies()
        _ = bet_p0
