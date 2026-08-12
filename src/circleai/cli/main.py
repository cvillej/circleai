"""Human CLI entrypoint (C12)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

import typer

from circleai.cli.display import print_envelope, print_issue_list, print_issue_result
from circleai.logging import configure_logging, get_logger
from circleai.cli.release import release_app
from circleai.transition_api.context import TransitionContext, create_context
from circleai.workspace.apply import apply_dict_file_bundle
from circleai.transition_api.handlers import (
    handle_arm_dispatch,
    handle_fix_tree,
    handle_issue_accept,
    handle_issue_complete,
    handle_issue_create,
    handle_issue_get,
    handle_issue_list,
    handle_orient,
    handle_resolve_gate,
)

HUMAN_ACTOR = "human"

app = typer.Typer(
    name="circleai",
    help="CircleAI human CLI — RepoPlan control plane (actor=human).",
    no_args_is_help=True,
)
issue_app = typer.Typer(help="Issue lifecycle (Postgres; orthogonal to RepoPlan).")
hooks_app = typer.Typer(help="Git hook installation for host enforcement.")
app.add_typer(issue_app, name="issue")
app.add_typer(hooks_app, name="hooks")
app.add_typer(release_app, name="release")


def _repo_option() -> Path | None:
    return typer.Option(None, "--repo", help="Git repo root (default: cwd / CIRCLEAI_REPO_ROOT).")


def _apply_bundle_option() -> bool:
    return typer.Option(
        True,
        "--apply-bundle/--no-apply-bundle",
        help="Write returned file_bundle to the repo working tree (host helper).",
    )


def _maybe_apply_bundle(
    ctx: TransitionContext,
    result: dict[str, Any],
    *,
    apply_bundle: bool,
) -> None:
    if not apply_bundle or result.get("ok") is not True:
        return
    if not result.get("file_bundle"):
        return
    written = apply_dict_file_bundle(ctx.adapter.root, result)
    typer.echo(f"Applied {len(written)} file(s) from file_bundle to {ctx.adapter.root}")


def _exit_on_failure(result: dict[str, Any]) -> None:
    if result.get("ok") is not True:
        raise typer.Exit(code=1)


@app.callback()
def main() -> None:
    """Human-only edges for CircleAI. All mutators inject actor=human."""
    configure_logging()
    get_logger(__name__).info("circleai_cli_starting")


@app.command("orient")
def orient_cmd(
    repo: Path | None = _repo_option(),
) -> None:
    """Show current WorkOrder and plan state."""
    ctx = create_context(repo)
    result = handle_orient(ctx)
    print_envelope(result)
    _exit_on_failure(result)


@app.command("arm-dispatch")
def arm_dispatch_cmd(
    expected_revision: int = typer.Option(..., help="Expected RepoPlan revision."),
    slice_id: str | None = typer.Option(None, help="Slice to arm (default: head open slice)."),
    cancel: bool = typer.Option(False, help="Cancel an armed dispatch."),
    apply_bundle: bool = _apply_bundle_option(),
    repo: Path | None = _repo_option(),
) -> None:
    """Arm or cancel dispatch (human-only)."""
    ctx = create_context(repo)
    result = handle_arm_dispatch(
        ctx,
        actor=HUMAN_ACTOR,
        expected_revision=expected_revision,
        slice_id=slice_id,
        cancel=cancel,
    )
    print_envelope(result)
    _exit_on_failure(result)
    _maybe_apply_bundle(ctx, result, apply_bundle=apply_bundle)


@app.command("resolve-gate")
def resolve_gate_cmd(
    expected_revision: int = typer.Option(..., help="Expected RepoPlan revision."),
    approval_id: str = typer.Option(..., help="Pending approval id."),
    resolution: str = typer.Option(..., help="Resolution (e.g. approve, pass, reject)."),
    apply_bundle: bool = _apply_bundle_option(),
    repo: Path | None = _repo_option(),
) -> None:
    """Resolve a pending approval gate (human-only)."""
    ctx = create_context(repo)
    result = handle_resolve_gate(
        ctx,
        actor=HUMAN_ACTOR,
        expected_revision=expected_revision,
        approval_id=approval_id,
        resolution=resolution,
    )
    print_envelope(result)
    _exit_on_failure(result)
    _maybe_apply_bundle(ctx, result, apply_bundle=apply_bundle)


@app.command("fix-tree")
def fix_tree_cmd(
    expected_revision: int | None = typer.Option(
        None,
        help="Expected revision (optional for escape hatch).",
    ),
    force_sor: bool = typer.Option(True, help="Force SOR commit on repair."),
    repo: Path | None = _repo_option(),
) -> None:
    """Human escape hatch to repair RepoPlan tree state."""
    ctx = create_context(repo)
    result = handle_fix_tree(
        ctx,
        actor=HUMAN_ACTOR,
        expected_revision=expected_revision,
        force_sor=force_sor,
    )
    print_envelope(result)
    _exit_on_failure(result)


@issue_app.command("list")
def issue_list_cmd(
    type: str | None = typer.Option(None, "--type", help="Filter: bug, change, or feature."),
    status: str | None = typer.Option(None, help="Filter: requested, accepted, or completed."),
    target_release: str | None = typer.Option(None, help="Filter by target release version."),
    fixed_in_release: str | None = typer.Option(None, help="Filter by fixed-in release version."),
    repo: Path | None = _repo_option(),
) -> None:
    """List tracked issues."""
    ctx = create_context(repo)
    result = handle_issue_list(
        ctx,
        type=type,
        status=status,
        target_release=target_release,
        fixed_in_release=fixed_in_release,
    )
    if result.get("ok") is True:
        print_issue_list(result.get("issues", []))
    else:
        print_issue_result(result)
    _exit_on_failure(result)


@issue_app.command("get")
def issue_get_cmd(
    issue_id: str = typer.Argument(..., help="Issue UUID."),
    repo: Path | None = _repo_option(),
) -> None:
    """Get one issue by id."""
    ctx = create_context(repo)
    result = handle_issue_get(ctx, issue_id=issue_id)
    print_issue_result(result)
    _exit_on_failure(result)


@issue_app.command("create")
def issue_create_cmd(
    type: str = typer.Option(..., "--type", help="bug, change, or feature."),
    title: str = typer.Option(..., help="Issue title."),
    description: str = typer.Option("", help="Issue description."),
    target_release: str | None = typer.Option(None, help="Planned target release version."),
    repo: Path | None = _repo_option(),
) -> None:
    """Create an issue (human reporter)."""
    ctx = create_context(repo)
    result = handle_issue_create(
        ctx,
        type=type,
        title=title,
        description=description,
        actor=HUMAN_ACTOR,
        target_release=target_release,
    )
    print_issue_result(result)
    _exit_on_failure(result)


@issue_app.command("accept")
def issue_accept_cmd(
    issue_id: str = typer.Argument(..., help="Issue UUID."),
    repo: Path | None = _repo_option(),
) -> None:
    """Accept a requested issue (human-only)."""
    ctx = create_context(repo)
    result = handle_issue_accept(ctx, actor=HUMAN_ACTOR, issue_id=issue_id)
    print_issue_result(result)
    _exit_on_failure(result)


@issue_app.command("complete")
def issue_complete_cmd(
    issue_id: str = typer.Argument(..., help="Issue UUID."),
    fixed_in_release: str | None = typer.Option(None, help="Release version that fixed the issue."),
    repo: Path | None = _repo_option(),
) -> None:
    """Complete an accepted issue (human-only)."""
    ctx = create_context(repo)
    result = handle_issue_complete(
        ctx,
        actor=HUMAN_ACTOR,
        issue_id=issue_id,
        fixed_in_release=fixed_in_release,
    )
    print_issue_result(result)
    _exit_on_failure(result)


@app.command("migrate-shapeup")
def migrate_shapeup_cmd(
    dump: Path = typer.Argument(..., help="Path to Shape Up pg_dump SQL file."),
    repo: Path = typer.Option(..., "--repo", help="Target git repo root to write .circleai/."),
    commit: bool = typer.Option(
        False,
        "--commit",
        help="Create one SOR git commit for .circleai/ after writing files.",
    ),
) -> None:
    """One-way migration: Shape Up Postgres dump → .circleai/ RepoPlan (C16)."""
    from circleai.migration.write import migrate_shapeup_to_repo

    if not dump.is_file():
        typer.echo(f"Dump file not found: {dump}", err=True)
        raise typer.Exit(code=1)
    if not (repo / ".git").exists():
        typer.echo(f"Not a git repository: {repo}", err=True)
        raise typer.Exit(code=1)

    bundle = migrate_shapeup_to_repo(dump, repo, commit=commit)
    typer.echo(
        f"Migrated {len(bundle.plan.pitches)} pitches to {repo / '.circleai'} "
        f"(revision {bundle.manifest.revision}, active={bundle.plan.pitch_queue[0]})"
    )
    if commit and bundle.manifest.last_sor_sha:
        typer.echo(f"SOR commit: {bundle.manifest.last_sor_sha}")


@hooks_app.command("install")
def hooks_install_cmd(
    repo: Path | None = _repo_option(),
) -> None:
    """Install CircleAI git hooks (core.hooksPath = .githooks)."""
    root = repo or Path.cwd()
    hooks_dir = root / ".githooks"
    commit_msg = hooks_dir / "commit-msg"
    if not commit_msg.is_file():
        typer.echo(f"Missing hook script: {commit_msg}", err=True)
        raise typer.Exit(code=1)
    commit_msg.chmod(commit_msg.stat().st_mode | 0o111)
    subprocess.run(
        ["git", "config", "core.hooksPath", ".githooks"],
        check=True,
        cwd=root,
    )
    typer.echo(f"Installed CircleAI git hooks from {hooks_dir}")


if __name__ == "__main__":
    app()
