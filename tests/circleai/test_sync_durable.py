"""Durable mutator agent-apply contract tests (S07 / T3 partial)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from sqlalchemy.orm import Session

from circleai.consent import propose_gate
from circleai.git_sor.paths import circleai_root
from circleai.models import Actor, ApprovalKind, DirtyState
from circleai.models.envelopes import SuccessEnvelope
from circleai.models.serde import load_plan
from circleai.models.sync import ApplyMode
from circleai.plan_integrity import PlanIntegrity
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import handle_propose_gate
from circleai.workspace.store import WorkspaceStore
from circleai.workspace.verify import VerifyStatus, verify_pending_apply
from sync_test_helpers import (
    apply_envelope,
    finish,
    seed_shaped_pitch,
    seed_sor,
)


def _circleai_snapshot(repo: Path) -> dict[str, str]:
    root = circleai_root(repo)
    if not root.is_dir():
        return {}
    return {
        path.relative_to(repo).as_posix(): path.read_text(encoding="utf-8")
        for path in root.rglob("*")
        if path.is_file()
    }


def _sor_commit_count(repo: Path) -> int:
    result = subprocess.run(
        ["git", "log", "--oneline", "--grep=circleai:"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    lines = [line for line in result.stdout.strip().split("\n") if line]
    return len(lines)


def test_t3_durable_propose_gate_returns_bundle_without_tree_write_or_commit(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_shaped_pitch(temp_git_repo, workspace_store, integrity)
    before = _circleai_snapshot(temp_git_repo)
    sor_commits_before = _sor_commit_count(temp_git_repo)

    result = propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id="p1",
    )

    assert result.ok is True
    assert isinstance(result, SuccessEnvelope)
    assert result.file_bundle
    assert result.pending_apply is True
    assert result.apply_mode == ApplyMode.DURABLE_TRANSITION
    assert result.revision == revision + 1
    assert result.dirty == DirtyState.CLEAN
    assert result.commit_reminder is not None
    assert "git add .circleai" in result.commit_reminder
    assert result.suggested_commit_message == f"circleai: propose_gate [{revision + 1}]"
    assert _circleai_snapshot(temp_git_repo) == before
    assert _sor_commit_count(temp_git_repo) == sor_commits_before

    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    pending = workspace_store.get_pending_apply(workspace.id)
    assert pending is not None
    assert pending.apply_mode == ApplyMode.DURABLE_TRANSITION.value
    assert pending.action == "propose_gate"
    assert pending.expected_revision_after == revision + 1

    apply_envelope(temp_git_repo, result)
    outcome = verify_pending_apply(temp_git_repo, workspace_store)

    assert outcome.status == VerifyStatus.CLEARED
    assert workspace_store.get_pending_apply(workspace.id) is None
    plan = load_plan((temp_git_repo / ".circleai" / "plan.json").read_text(encoding="utf-8"))
    assert plan.dirty == DirtyState.CLEAN
    assert "bet-1" in plan.approvals_index


def test_propose_gate_handler_serializes_apply_fields(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    base = TransitionContext.from_repo(temp_git_repo)
    seed_sor(temp_git_repo, workspace_store)
    db_session.commit()
    ctx = TransitionContext(
        adapter=base.adapter,
        integrity=PlanIntegrity(base.adapter, workspace_store=workspace_store),
    )
    revision = seed_shaped_pitch(temp_git_repo, workspace_store, ctx.integrity)
    db_session.commit()
    before = _circleai_snapshot(temp_git_repo)

    response = handle_propose_gate(
        ctx,
        actor="agent",
        expected_revision=revision,
        kind=ApprovalKind.BET.value,
        approval_id="bet-1",
        target_pitch_id="p1",
    )

    assert response["ok"] is True
    assert response["pending_apply"] is True
    assert response["apply_mode"] == ApplyMode.DURABLE_TRANSITION.value
    assert response["file_bundle"]
    assert response["bundle_hash"]
    assert response["commit_reminder"]
    assert response["suggested_commit_message"] == f"circleai: propose_gate [{revision + 1}]"
    assert response["dirty"] == DirtyState.CLEAN.value
    assert response["work_order"] is not None
    assert _circleai_snapshot(temp_git_repo) == before
