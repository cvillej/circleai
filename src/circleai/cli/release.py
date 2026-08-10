"""Release CLI subcommands."""

from __future__ import annotations

from pathlib import Path

import typer

from circleai.issues.db import uow_scope
from circleai.release.cut import cut_release, format_status
from circleai.release.stamps import check_stamps
from circleai.releases.service import ReleaseService

release_app = typer.Typer(help="Product version stamps and release cut.")


def _repo_option() -> Path | None:
    return typer.Option(None, "--repo", help="CircleAI monorepo root (default: discover from cwd).")


@release_app.command("status")
def release_status_cmd(repo: Path | None = _repo_option()) -> None:
    """Show version SoT, stamp matrix, and git cleanliness."""
    typer.echo(format_status(repo))


@release_app.command("check")
def release_check_cmd(repo: Path | None = _repo_option()) -> None:
    """Fail if delivery-surface version stamps disagree."""
    ok, records = check_stamps(repo)
    for record in records:
        status = "ok" if record.ok else "DRIFT"
        typer.echo(f"{record.name}: {record.value!r} [{status}]")
    if not ok:
        raise typer.Exit(code=1)
    typer.echo("All release stamps match.")


@release_app.command("cut")
def release_cut_cmd(
    bump: str | None = typer.Option(None, help="Semver bump: major, minor, or patch."),
    set_version: str | None = typer.Option(None, "--set", help="Explicit semver to cut."),
    dry_run: bool = typer.Option(False, help="Compute next version without writing files."),
    allow_dirty: bool = typer.Option(False, help="Allow cut on a dirty working tree."),
    commit: bool = typer.Option(False, help="Git commit stamp changes after cut."),
    tag: bool = typer.Option(False, help="Create annotated git tag after cut."),
    no_sync: bool = typer.Option(False, help="Skip plugins/circleai sync after stamp rewrite."),
    no_pg: bool = typer.Option(False, help="Skip Postgres release record even when tagging."),
    repo: Path | None = _repo_option(),
) -> None:
    """Cut a lockstep product release across Python, MCP, and Cursor plugin stamps."""
    result = cut_release(
        bump=bump,
        set_version=set_version,
        root=repo,
        dry_run=dry_run,
        allow_dirty=allow_dirty,
        commit=commit,
        tag=tag,
        sync_plugin=not no_sync,
        record_pg=not no_pg,
    )
    prefix = "dry-run: " if result.dry_run else ""
    typer.echo(f"{prefix}cut v{result.version} ({result.git_tag})")
    if result.written_paths:
        typer.echo(f"wrote {len(result.written_paths)} path(s)")
    if result.committed:
        typer.echo("committed stamp changes")
    if result.tagged:
        typer.echo(f"tagged {result.git_tag}")
    if result.pg_recorded:
        typer.echo("recorded release in Postgres")


@release_app.command("plan")
def release_plan_cmd(
    version: str = typer.Argument(..., help="Semver to plan."),
    notes: str = typer.Option("", help="Optional release notes."),
) -> None:
    """Create or fetch a planned release row in Postgres."""
    try:
        with uow_scope() as session:
            release = ReleaseService(session).plan(version=version, notes=notes)
    except RuntimeError as exc:
        if "DATABASE_URL" in str(exc):
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        raise
    typer.echo(f"planned release {release.version} ({release.status})")


@release_app.command("list")
def release_list_cmd() -> None:
    """List releases recorded in Postgres."""
    try:
        with uow_scope() as session:
            releases = ReleaseService(session).list_releases()
    except RuntimeError as exc:
        if "DATABASE_URL" in str(exc):
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        raise
    if not releases:
        typer.echo("No releases.")
        return
    for release in releases:
        tag = release.git_tag or "—"
        typer.echo(f"{release.version}\t{release.status}\t{tag}")
