"""CLI tests for CircleAI human CLI (C12)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.cli.main import app
from circleai.consent import propose_gate, resolve_gate
from circleai.execution import SliceDef, backlog_upsert
from circleai.models.enums import Actor, ApprovalKind, BetResolution, DispatchState, WorkOrderAction
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import handle_issue_create

runner = CliRunner()


def _commit_readme(repo: Path) -> None:
    readme = repo / "README.md"
    readme.write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _seed_sor(repo: Path) -> TransitionContext:
    _commit_readme(repo)
    ctx = TransitionContext.from_repo(repo)
    result = ctx.integrity.run_durable_mutator(
        action="seed",
        expected_revision=0,
        mutate=lambda _bundle: None,
    )
    assert result.ok is True
    return ctx


def _full_pitch_fields() -> PitchFields:
    return PitchFields(
        problem="Users cannot log in",
        approach="Add OAuth",
        rabbit_holes="Third-party rate limits",
        no_gos="No social login",
        done_when="Login works in staging",
    )


def _seed_active_pitch(ctx: TransitionContext, pitch_id: str = "p1") -> int:
    pitch_upsert(
        ctx.integrity,
        pitch_id=pitch_id,
        queue_position=0,
        fields=_full_pitch_fields(),
    )
    pitch_mark_shaped(ctx.integrity, pitch_id=pitch_id, expected_revision=1)
    revision = ctx.integrity._load_bundle().manifest.revision
    propose_gate(
        ctx.integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id=pitch_id,
    )
    revision = ctx.integrity._load_bundle().manifest.revision
    resolve_gate(
        ctx.integrity,
        approval_id="bet-1",
        resolution=BetResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )
    assert ctx.integrity._load_bundle().plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    return ctx.integrity._load_bundle().manifest.revision


def _seed_backlog(ctx: TransitionContext, slice_ids: list[str] | None = None) -> None:
    ids = slice_ids or ["s1"]
    backlog_upsert(
        ctx.integrity,
        slices={sid: SliceDef(title=f"Slice {sid}") for sid in ids},
        backlog_order=ids,
    )


def test_orient_smoke(temp_git_repo: Path) -> None:
    _seed_sor(temp_git_repo)

    result = runner.invoke(app, ["orient", "--repo", str(temp_git_repo)])

    assert result.exit_code == 0
    assert "WorkOrder" in result.stdout
    assert "action=" in result.stdout


def test_cli_help_has_no_actor_flag() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "--actor" not in result.stdout


def test_arm_dispatch_via_cli(temp_git_repo: Path) -> None:
    ctx = _seed_sor(temp_git_repo)
    _seed_active_pitch(ctx)
    _seed_backlog(ctx)
    revision = ctx.integrity._load_bundle().manifest.revision

    result = runner.invoke(
        app,
        [
            "arm-dispatch",
            "--repo",
            str(temp_git_repo),
            "--expected-revision",
            str(revision),
        ],
    )

    assert result.exit_code == 0
    assert WorkOrderAction.START_SLICE.value in result.stdout


def test_issue_accept_via_cli(
    temp_git_repo: Path,
    db_session: Session,
) -> None:
    ctx = _seed_sor(temp_git_repo)
    create_result = handle_issue_create(
        ctx,
        type="bug",
        title="CLI accept test",
        actor="agent",
    )
    issue_id = create_result["issue"]["id"]

    result = runner.invoke(
        app,
        [
            "issue",
            "accept",
            issue_id,
            "--repo",
            str(temp_git_repo),
        ],
    )

    assert result.exit_code == 0
    assert "accepted" in result.stdout


def test_arm_dispatch_failure_exits_nonzero(temp_git_repo: Path) -> None:
    _seed_sor(temp_git_repo)

    result = runner.invoke(
        app,
        [
            "arm-dispatch",
            "--repo",
            str(temp_git_repo),
            "--expected-revision",
            "999",
        ],
    )

    assert result.exit_code != 0


def test_resolve_gate_apply_bundle_via_cli(
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _seed_sor(temp_git_repo)
    pitch_upsert(
        ctx.integrity,
        pitch_id="p1",
        queue_position=0,
        fields=_full_pitch_fields(),
    )
    pitch_mark_shaped(ctx.integrity, pitch_id="p1", expected_revision=1)
    revision = ctx.integrity._load_bundle().manifest.revision
    propose_gate(
        ctx.integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id="p1",
    )
    revision = ctx.integrity._load_bundle().manifest.revision

    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")

    result = runner.invoke(
        app,
        [
            "resolve-gate",
            "--repo",
            str(temp_git_repo),
            "--expected-revision",
            str(revision),
            "--approval-id",
            "bet-1",
            "--resolution",
            "approve",
            "--apply-bundle",
        ],
    )

    assert result.exit_code == 0
    assert "Applied" in result.stdout
    assert "commit_reminder" in result.stdout.lower() or "git add .circleai" in result.stdout
    plan_file = temp_git_repo / ".circleai" / "plan.json"
    assert plan_file.is_file()
    assert ctx.integrity._load_bundle().plan.dispatch.state == DispatchState.AWAIT_DISPATCH


def test_resolve_gate_no_apply_bundle_skips_write(
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _seed_sor(temp_git_repo)
    pitch_upsert(
        ctx.integrity,
        pitch_id="p1",
        queue_position=0,
        fields=_full_pitch_fields(),
    )
    pitch_mark_shaped(ctx.integrity, pitch_id="p1", expected_revision=1)
    revision = ctx.integrity._load_bundle().manifest.revision
    propose_gate(
        ctx.integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id="p1",
    )
    revision = ctx.integrity._load_bundle().manifest.revision
    before = (temp_git_repo / ".circleai" / "plan.json").read_text(encoding="utf-8")

    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")

    result = runner.invoke(
        app,
        [
            "resolve-gate",
            "--repo",
            str(temp_git_repo),
            "--expected-revision",
            str(revision),
            "--approval-id",
            "bet-1",
            "--resolution",
            "approve",
            "--no-apply-bundle",
        ],
    )

    assert result.exit_code == 0
    assert "Applied" not in result.stdout
    assert (temp_git_repo / ".circleai" / "plan.json").read_text(encoding="utf-8") == before
