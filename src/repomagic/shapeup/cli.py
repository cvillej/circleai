from __future__ import annotations

import subprocess
from datetime import date
from pathlib import Path

import typer
from rich.console import Console
from rich.table import Table

from repomagic.config import find_repo_root
from repomagic.shapeup.db import session_scope
from repomagic.shapeup.models import Appetite, CyclePhase, HillPhase, PitchStatus
from repomagic.shapeup.service import ShapeUpService

app = typer.Typer(
    name="repomagic-shapeup",
    help="Shape Up project planning for repomagic.",
    no_args_is_help=True,
)
console = Console()

cycle_app = typer.Typer(help="Cycle commands.")
pitch_app = typer.Typer(help="Pitch commands.")
bet_app = typer.Typer(help="Betting table commands.")
scope_app = typer.Typer(help="Scope commands.")
hill_app = typer.Typer(help="Hill chart commands.")
decision_app = typer.Typer(help="Decision log commands.")
hooks_app = typer.Typer(help="Git hooks commands.")

app.add_typer(cycle_app, name="cycle")
app.add_typer(pitch_app, name="pitch")
app.add_typer(bet_app, name="bet")
app.add_typer(scope_app, name="scope")
app.add_typer(hill_app, name="hill")
app.add_typer(decision_app, name="decision")
app.add_typer(hooks_app, name="hooks")


@cycle_app.command("current")
def cycle_current() -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        cycle = svc.current_cycle()
        if cycle is None:
            console.print("[yellow]No active cycle.[/yellow]")
            return
        console.print(
            f"[bold]{cycle.name}[/bold]  {cycle.starts_on} → {cycle.ends_on}  "
            f"phase={cycle.phase.value}"
        )
        if cycle.notes:
            console.print(cycle.notes)


@cycle_app.command("list")
def cycle_list() -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        table = Table("Name", "Start", "End", "Phase", "Notes")
        for cycle in svc.list_cycles():
            table.add_row(
                cycle.name,
                str(cycle.starts_on),
                str(cycle.ends_on),
                cycle.phase.value,
                (cycle.notes or "")[:60],
            )
        console.print(table)


@cycle_app.command("create")
def cycle_create(
    name: str = typer.Option(..., help="Cycle name."),
    starts_on: str = typer.Option(..., help="Start date (YYYY-MM-DD)."),
    ends_on: str = typer.Option(..., help="End date (YYYY-MM-DD)."),
    phase: CyclePhase = typer.Option(..., help="shaping, building, cooldown, or closed."),
    notes: str | None = typer.Option(None),
) -> None:
    start = date.fromisoformat(starts_on)
    end = date.fromisoformat(ends_on)
    with session_scope() as session:
        svc = ShapeUpService(session)
        cycle = svc.create_cycle(
            name=name,
            starts_on=start,
            ends_on=end,
            phase=phase,
            notes=notes,
        )
        console.print(
            f"Created cycle {cycle.name}  {cycle.starts_on} → {cycle.ends_on}  "
            f"phase={cycle.phase.value}"
        )


@cycle_app.command("set-phase")
def cycle_set_phase(
    name: str = typer.Option(..., help="Cycle name."),
    phase: CyclePhase = typer.Option(..., help="shaping, building, cooldown, or closed."),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        cycle = svc.set_cycle_phase(name, phase)
        console.print(f"Cycle {cycle.name} phase → {cycle.phase.value}")


@cycle_app.command("activate")
def cycle_activate(
    name: str = typer.Option(..., help="Cycle name to move to building."),
) -> None:
    """Set cycle to building and activate STOPPED bets on that cycle."""
    with session_scope() as session:
        svc = ShapeUpService(session)
        svc.activate_cycle_bets(name)
        console.print(f"Activated cycle {name} (building; STOPPED bets → in_progress).")


@app.command("status")
def status() -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        summary = svc.status()
        if summary.current_cycle:
            console.print(
                f"[bold]Cycle:[/bold] {summary.current_cycle.name} "
                f"({summary.current_cycle.phase.value})"
            )
        else:
            console.print("[yellow]No active cycle.[/yellow]")

        if not summary.h1_bets:
            console.print("[dim]No in-progress H1 bets.[/dim]")
            return

        table = Table("Pitch", "Scopes", "Circuit")
        for bet in summary.h1_bets:
            scope_summary = ", ".join(
                f"{s.name} ({s.status.value})" for s in sorted(bet.scopes, key=lambda x: x.sort_order)
            )
            table.add_row(
                bet.pitch.external_id or bet.pitch.title,
                scope_summary or "-",
                bet.circuit_breaker.value,
            )
        console.print(table)

        for note in summary.open_rabbit_holes:
            console.print(f"[yellow]Rabbit hole:[/yellow] {note}")


@app.command("next")
def next_cmd(limit: int = typer.Option(10, help="Max related scopes to show.")) -> None:
    """Deterministic answer to “what work is next?” — primary SoT for agents."""
    with session_scope() as session:
        svc = ShapeUpService(session)
        rec = svc.whats_next(limit=limit)
        console.print(f"[bold]Answer:[/bold] {rec.work}")
        if rec.gate:
            console.print(f"[bold]Gate:[/bold] {rec.gate}")
        console.print(f"[bold]Mode:[/bold] {rec.mode}")
        console.print(f"[bold]Why:[/bold] {rec.why}")
        if rec.focus_cycle_name:
            console.print(f"[bold]Focus cycle:[/bold] {rec.focus_cycle_name}")
        if rec.pitch_external_id:
            console.print(f"[bold]Pitch:[/bold] {rec.pitch_external_id}")
        if rec.bet_id is not None:
            console.print(f"[bold]Bet:[/bold] {rec.bet_id}")
        if rec.scope_id is not None:
            console.print(f"[bold]Scope:[/bold] {rec.scope_id} ({rec.scope_name})")
        if rec.dependency_blockers:
            console.print(
                f"[yellow]Blocked by:[/yellow] {', '.join(rec.dependency_blockers)}"
            )
        if rec.hygiene:
            console.print("[bold]Hygiene:[/bold]")
            for note in rec.hygiene:
                console.print(f"  - {note}")
        if rec.scopes:
            table = Table("Pitch", "Scope", "Status", "Cycle", "Reason")
            for item in rec.scopes:
                table.add_row(
                    item.pitch_external_id or item.pitch_title,
                    f"{item.scope_id}: {item.scope_name}",
                    item.status.value,
                    item.cycle_name or "-",
                    item.reason,
                )
            console.print(table)


@pitch_app.command("create")
def pitch_create(
    external_id: str = typer.Option(..., help="Stable pitch id, e.g. P5."),
    title: str = typer.Option(...),
    problem: str = typer.Option(...),
    appetite: Appetite = typer.Option(...),
    horizon: str = typer.Option(..., help="H1, H2, or H3."),
    solution: str | None = typer.Option(None),
    rabbit_holes: str | None = typer.Option(None),
    no_gos: str | None = typer.Option(None),
    done_when: str | None = typer.Option(None),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        pitch = svc.create_pitch(
            external_id=external_id,
            title=title,
            problem=problem,
            appetite=appetite,
            horizon_code=horizon,
            solution_md=solution,
            rabbit_holes_md=rabbit_holes,
            no_gos_md=no_gos,
            done_when_md=done_when,
            status=PitchStatus.SHAPED,
        )
        console.print(f"Created pitch {pitch.external_id}: {pitch.title}")


@pitch_app.command("show")
def pitch_show(external_id: str) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        pitch = svc.get_pitch(external_id)
        if pitch is None:
            raise typer.Exit(code=1)
        console.print(f"[bold]{pitch.external_id}[/bold] {pitch.title}")
        console.print(f"Horizon: {pitch.horizon.code}  Appetite: {pitch.appetite.value}")
        console.print(f"Status: {pitch.status.value}")
        console.print(f"\n[bold]Problem[/bold]\n{pitch.problem}")
        if pitch.solution_md:
            console.print(f"\n[bold]Solution[/bold]\n{pitch.solution_md}")
        if pitch.rabbit_holes_md:
            console.print(f"\n[bold]Rabbit holes[/bold]\n{pitch.rabbit_holes_md}")
        if pitch.no_gos_md:
            console.print(f"\n[bold]No-gos[/bold]\n{pitch.no_gos_md}")
        if pitch.done_when_md:
            console.print(f"\n[bold]Done when[/bold]\n{pitch.done_when_md}")


@pitch_app.command("list")
def pitch_list(horizon: str | None = typer.Option(None, help="Filter by H1/H2/H3.")) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        table = Table("ID", "Title", "Horizon", "Appetite", "Status")
        for pitch in svc.list_pitches(horizon):
            table.add_row(
                pitch.external_id or "-",
                pitch.title,
                pitch.horizon.code,
                pitch.appetite.value,
                pitch.status.value,
            )
        console.print(table)


@pitch_app.command("depend")
def pitch_depend(
    pitch: str = typer.Option(..., help="Pitch that is blocked (e.g. P3)."),
    on: str = typer.Option(..., help="Pitch that must be DONE first (e.g. P1)."),
) -> None:
    """Record that --pitch depends on --on being DONE before recommend-to-bet."""
    with session_scope() as session:
        svc = ShapeUpService(session)
        dep = svc.add_pitch_dependency(pitch, on)
        console.print(
            f"Dependency: {pitch} depends on {on} "
            f"(pitch_id={dep.pitch_id}, depends_on={dep.depends_on_pitch_id})"
        )


@pitch_app.command("set-horizon")
def pitch_set_horizon(
    external_id: str = typer.Option(..., help="Pitch external id."),
    horizon: str = typer.Option(..., help="H1, H2, or H3."),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        pitch = svc.set_pitch_horizon(external_id, horizon)
        console.print(f"Pitch {pitch.external_id} horizon → {pitch.horizon.code}")


@bet_app.command("place")
def bet_place(
    pitch: str = typer.Option(..., help="Pitch external id."),
    cycle: str = typer.Option(..., help="Cycle name."),
    notes: str | None = typer.Option(None),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        bet = svc.place_bet(pitch_external_id=pitch, cycle_name=cycle, notes=notes)
        console.print(f"Bet placed: pitch={pitch} cycle={cycle} bet_id={bet.id}")


@bet_app.command("pass")
def bet_pass(
    pitch: str = typer.Option(...),
    cycle: str = typer.Option(...),
    notes: str | None = typer.Option(None),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        bet = svc.pass_pitch(pitch_external_id=pitch, cycle_name=cycle, notes=notes)
        console.print(f"Pitch passed: pitch={pitch} bet_id={bet.id}")


@bet_app.command("list")
def bet_list(cycle: str | None = typer.Option(None)) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        table = Table("Bet", "Pitch", "Cycle", "Decision", "Circuit")
        for bet in svc.list_bets(cycle):
            table.add_row(
                str(bet.id),
                bet.pitch.external_id or bet.pitch.title,
                bet.cycle.name,
                bet.decision.value,
                bet.circuit_breaker.value,
            )
        console.print(table)


@bet_app.command("ship")
def bet_ship(
    pitch: str = typer.Option(..., help="Pitch external id."),
    note: str | None = typer.Option(None, help="Optional ship note."),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        bet = svc.ship_bet(pitch_external_id=pitch, note=note)
        console.print(
            f"Shipped pitch={pitch} bet_id={bet.id} circuit={bet.circuit_breaker.value}"
        )


@scope_app.command("add")
def scope_add(
    pitch: str = typer.Option(...),
    name: str = typer.Option(...),
    description: str | None = typer.Option(None),
    order: int = typer.Option(0, help="Sort order."),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        scope = svc.add_scope(
            pitch_external_id=pitch,
            name=name,
            description=description,
            sort_order=order,
        )
        console.print(f"Added scope {scope.id}: {scope.name}")


@scope_app.command("cut")
def scope_cut(scope_id: int, note: str | None = typer.Option(None)) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        scope = svc.cut_scope(scope_id, note=note)
        console.print(f"Cut scope {scope.id}: {scope.name}")


@scope_app.command("list")
def scope_list(pitch: str = typer.Option(...)) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        table = Table("ID", "Name", "Status", "Order")
        for scope in svc.list_scopes_for_pitch(pitch):
            table.add_row(str(scope.id), scope.name, scope.status.value, str(scope.sort_order))
        console.print(table)


@scope_app.command("done")
def scope_done(scope_id: int, note: str | None = typer.Option(None)) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        scope = svc.mark_scope_done(scope_id, note=note)
        console.print(f"Done scope {scope.id}: {scope.name}")


@scope_app.command("close")
def scope_close(
    scope_id: int,
    note: str | None = typer.Option(None, help="Closeout note stored on the hill chart."),
    decision_kind: str | None = typer.Option(
        None, help="Optional decision log kind (e.g. shaped, built)."
    ),
    decision_body: str | None = typer.Option(
        None, help="Optional decision log body (required with --decision-kind)."
    ),
) -> None:
    """Mark scope done, optionally record a decision, and show next work."""
    if (decision_kind is None) != (decision_body is None):
        raise typer.BadParameter(
            "Provide both --decision-kind and --decision-body, or neither."
        )
    with session_scope() as session:
        svc = ShapeUpService(session)
        result = svc.close_scope(
            scope_id,
            note=note,
            decision_kind=decision_kind,
            decision_body=decision_body,
        )
        scope = result.scope
        pitch = scope.bet.pitch
        console.print(f"Done scope {scope.id}: {scope.name} (status={scope.status.value})")
        if result.decision_id is not None:
            console.print(f"Recorded decision {result.decision_id}")
        if pitch.external_id:
            for listed in svc.list_scopes_for_pitch(pitch.external_id):
                if listed.id == scope.id:
                    console.print(
                        f"Verified: scope {listed.id} status={listed.status.value}"
                    )
                    break
        console.print(f"[bold]Next:[/bold] {result.next_work}")


@scope_app.command("close-from-commit-msg")
def scope_close_from_commit_msg(
    commit_msg_file: Path = typer.Argument(
        ...,
        help="Path to commit message file (git commit-msg hook arg).",
        exists=True,
        readable=True,
    ),
) -> None:
    """Close scopes listed in Closes-Scope trailers; no-op when none present."""
    message = commit_msg_file.read_text(encoding="utf-8")
    with session_scope() as session:
        svc = ShapeUpService(session)
        try:
            results = svc.close_scopes_from_commit_message(message)
        except ValueError as exc:
            console.print(f"[red]{exc}[/red]")
            raise typer.Exit(code=1) from exc
        if not results:
            return
        for result in results:
            if result.closed:
                console.print(f"Closed scope {result.scope_id}: {result.scope_name}")
                if result.decision_id is not None:
                    console.print(f"Recorded decision {result.decision_id}")
            else:
                console.print(f"Scope {result.scope_id} already done: {result.scope_name}")


@hooks_app.command("install")
def hooks_install() -> None:
    """Set core.hooksPath to .githooks for this repository."""
    repo_root = find_repo_root()
    hooks_dir = repo_root / ".githooks"
    if not hooks_dir.is_dir():
        console.print(f"[red]Missing hooks directory: {hooks_dir}[/red]")
        raise typer.Exit(code=1)
    subprocess.run(
        ["git", "config", "core.hooksPath", ".githooks"],
        check=True,
        cwd=repo_root,
    )
    console.print(f"Installed git hooks from {hooks_dir}")


@hill_app.command("update")
def hill_update(
    scope_id: int,
    phase: HillPhase = typer.Option(...),
    note: str | None = typer.Option(None),
    position: int | None = typer.Option(None, min=0, max=100),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        update = svc.record_hill_update(
            scope_id=scope_id,
            phase=phase,
            note=note,
            position_pct=position,
        )
        console.print(f"Hill update {update.id} on scope {scope_id}: {phase.value}")


@decision_app.command("record")
def decision_record(
    subject_type: str = typer.Option(...),
    subject_id: int = typer.Option(...),
    kind: str = typer.Option(...),
    body: str = typer.Option(..., help="Markdown body."),
) -> None:
    with session_scope() as session:
        svc = ShapeUpService(session)
        entry = svc.record_decision(
            subject_type=subject_type,
            subject_id=subject_id,
            kind=kind,
            body_md=body,
        )
        console.print(f"Recorded decision {entry.id}")


@decision_app.command("list")
def decision_list(
    scope_id: int | None = typer.Option(None, help="Filter to a scope id."),
    subject_type: str = typer.Option("scope", help="Decision subject type."),
) -> None:
    """List decision log entries for debugging closeout history."""
    with session_scope() as session:
        svc = ShapeUpService(session)
        entries = svc.list_decisions(
            subject_type=subject_type,
            subject_id=scope_id,
        )
        if not entries:
            console.print("[dim]No decisions found.[/dim]")
            return
        table = Table("ID", "Subject", "Kind", "Recorded", "Body")
        for entry in entries:
            body_preview = (entry.body_md or "").replace("\n", " ")[:60]
            table.add_row(
                str(entry.id),
                f"{entry.subject_type}:{entry.subject_id}",
                entry.kind,
                str(entry.decided_at),
                body_preview,
            )
        console.print(table)


@app.command("seed")
def seed() -> None:
    """Seed the repomagic Shape Up plan (idempotent)."""
    with session_scope() as session:
        svc = ShapeUpService(session)
        svc.seed_repomagic_plan()
        console.print("Seed complete (skipped if already seeded).")


@app.command("apply-audit")
def apply_audit() -> None:
    """Apply plan audit corrections to pitches, cycles, and scopes (idempotent)."""
    with session_scope() as session:
        svc = ShapeUpService(session)
        svc.apply_plan_audit()
        console.print("Plan audit applied (skipped if already applied).")


@app.command("doctor")
def doctor_cmd() -> None:
    """Report Shape Up desync errors (delegates to audit, errors only)."""
    with session_scope() as session:
        svc = ShapeUpService(session)
        findings = svc.doctor()
        if not findings:
            console.print("[green]No Shape Up desyncs found.[/green]")
            return
        console.print("[yellow]Shape Up desyncs:[/yellow]")
        for finding in findings:
            console.print(f"  [{finding.kind}] {finding.message}")
        raise typer.Exit(code=1)


@app.command("audit")
def audit_cmd(
    strict: bool = typer.Option(
        False, help="Treat warnings (missing decisions, stale doc headers) as errors."
    ),
) -> None:
    """Full Shape Up audit: errors and warnings across DB state and docs."""
    with session_scope() as session:
        svc = ShapeUpService(session)
        findings = svc.audit(strict=strict)
        if not findings:
            console.print("[green]Shape Up audit clean.[/green]")
            return
        errors = [f for f in findings if f.severity == "error"]
        warnings = [f for f in findings if f.severity == "warning"]
        if errors:
            console.print("[yellow]Errors:[/yellow]")
            for finding in errors:
                console.print(f"  [{finding.kind}] {finding.message}")
        if warnings:
            console.print("[dim]Warnings:[/dim]")
            for finding in warnings:
                console.print(f"  [{finding.kind}] {finding.message}")
        if errors or (strict and warnings):
            raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
