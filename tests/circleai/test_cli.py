"""CLI tests for CircleAI human CLI (C12)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from circleai.cli.main import app
from circleai.consent import propose_gate
from circleai.models import Actor, ApprovalKind
from circleai.models.enums import DispatchState, WorkOrderAction
from circleai.transition_api.handlers import handle_issue_create
from circleai.workspace.store import WorkspaceStore
from contract_helpers import (
    finish as finish_handler,
    full_pitch_fields,
    seed_active_pitch,
    seed_backlog,
    seed_shaped_pitch,
    seed_sor,
)
from sync_test_helpers import finish

runner = CliRunner()


def test_orient_smoke(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    seed_sor(temp_git_repo, workspace_store)

    result = runner.invoke(app, ["orient", "--repo", str(temp_git_repo)])

    assert result.exit_code == 0
    assert "WorkOrder" in result.stdout
    assert "action=" in result.stdout


def test_cli_help_has_no_actor_flag() -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert "--actor" not in result.stdout


def test_arm_dispatch_via_cli(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    ctx = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(ctx, workspace_store)
    seed_backlog(ctx, workspace_store)
    revision = ctx.integrity._load_bundle().manifest.revision

    result = runner.invoke(
        app,
        [
            "arm-dispatch",
            "--repo",
            str(temp_git_repo),
            "--expected-revision",
            str(revision),
            "--apply-bundle",
        ],
    )

    assert result.exit_code == 0
    assert "Applied" in result.stdout
    reloaded = ctx.integrity._load_bundle()
    assert reloaded.plan.dispatch.state == DispatchState.DISPATCH_ARMED

    orient_result = runner.invoke(app, ["orient", "--repo", str(temp_git_repo)])
    assert orient_result.exit_code == 0
    assert WorkOrderAction.START_SLICE.value in orient_result.stdout


def test_issue_accept_via_cli(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    ctx = seed_sor(temp_git_repo, workspace_store)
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


def test_arm_dispatch_failure_exits_nonzero(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    seed_sor(temp_git_repo, workspace_store)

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
    workspace_store: WorkspaceStore,
) -> None:
    ctx = seed_sor(temp_git_repo, workspace_store)
    seed_shaped_pitch(ctx, workspace_store)
    finish_handler(
        ctx,
        workspace_store,
        propose_gate(
            ctx.integrity,
            kind=ApprovalKind.BET,
            expected_revision=ctx.integrity._load_bundle().manifest.revision,
            actor=Actor.AGENT,
            approval_id="bet-1",
            target_pitch_id="p1",
        ),
    )
    revision = ctx.integrity._load_bundle().manifest.revision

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
    workspace_store: WorkspaceStore,
) -> None:
    from circleai.betting import pitch_mark_shaped, pitch_upsert

    ctx = seed_sor(temp_git_repo, workspace_store)
    finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(
            ctx.integrity,
            pitch_id="p1",
            queue_position=0,
            fields=full_pitch_fields(),
        ),
    )
    finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(ctx.integrity, pitch_id="p1", expected_revision=1),
    )
    revision = finish(
        temp_git_repo,
        workspace_store,
        propose_gate(
            ctx.integrity,
            kind=ApprovalKind.BET,
            expected_revision=ctx.integrity._load_bundle().manifest.revision,
            actor=Actor.AGENT,
            approval_id="bet-1",
            target_pitch_id="p1",
        ),
    ).revision
    before = (temp_git_repo / ".circleai" / "plan.json").read_text(encoding="utf-8")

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
    after = (temp_git_repo / ".circleai" / "plan.json").read_text(encoding="utf-8")
    assert after == before
