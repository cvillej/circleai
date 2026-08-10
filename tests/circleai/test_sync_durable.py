"""Durable mutator agent-apply contract tests (S07 / T3 partial)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import propose_gate
from circleai.git_sor import GitSorAdapter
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


@pytest.fixture
def workspace_store(db_session: Session) -> WorkspaceStore:
    return WorkspaceStore(db_session)


def _commit_readme(repo: Path) -> None:
    readme = repo / "README.md"
    readme.write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=repo,
        check=True,
        capture_output=True,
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


def _full_pitch_fields() -> PitchFields:
    return PitchFields(
        problem="Users cannot log in",
        approach="Add OAuth",
        rabbit_holes="Third-party rate limits",
        no_gos="No social login",
        done_when="Login works in staging",
    )


def _seed_sor(integrity: PlanIntegrity) -> None:
    result = integrity.run_durable_mutator(
        action="seed",
        expected_revision=0,
        mutate=lambda _bundle: None,
    )
    assert result.ok is True


def _seed_shaped_pitch(integrity: PlanIntegrity, pitch_id: str = "p1") -> int:
    pitch_upsert(
        integrity,
        pitch_id=pitch_id,
        queue_position=0,
        fields=_full_pitch_fields(),
    )
    result = pitch_mark_shaped(integrity, pitch_id=pitch_id, expected_revision=1)
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def apply_file_bundle(repo_root: Path, envelope: SuccessEnvelope) -> None:
    assert envelope.file_bundle is not None
    for entry in envelope.file_bundle:
        path = repo_root / entry.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry.content, encoding="utf-8")


def test_t3_durable_propose_gate_returns_bundle_without_tree_write_or_commit(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _commit_readme(temp_git_repo)
    legacy = PlanIntegrity(GitSorAdapter(temp_git_repo))
    _seed_sor(legacy)
    revision = _seed_shaped_pitch(legacy)
    before = _circleai_snapshot(temp_git_repo)
    sor_commits_before = _sor_commit_count(temp_git_repo)

    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    integrity = PlanIntegrity(
        GitSorAdapter(temp_git_repo),
        workspace_store=workspace_store,
    )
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

    apply_file_bundle(temp_git_repo, result)
    outcome = verify_pending_apply(temp_git_repo, workspace_store)

    assert outcome.status == VerifyStatus.CLEARED
    assert workspace_store.get_pending_apply(workspace.id) is None
    plan = load_plan((temp_git_repo / ".circleai" / "plan.json").read_text(encoding="utf-8"))
    assert plan.dirty == DirtyState.CLEAN
    assert "bet-1" in plan.approvals_index


def test_durable_flag_off_still_writes_tree_and_commits_sor(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    integrity = PlanIntegrity(GitSorAdapter(temp_git_repo))
    _seed_sor(integrity)
    revision = _seed_shaped_pitch(integrity)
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
    assert result.file_bundle is None
    assert result.pending_apply is False
    assert _sor_commit_count(temp_git_repo) == sor_commits_before + 1
    plan_file = temp_git_repo / ".circleai" / "plan.json"
    assert plan_file.is_file()
    plan = load_plan(plan_file.read_text(encoding="utf-8"))
    assert "bet-1" in plan.approvals_index


def test_propose_gate_handler_serializes_apply_fields(
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _commit_readme(temp_git_repo)
    ctx = TransitionContext.from_repo(temp_git_repo)
    _seed_sor(ctx.integrity)
    revision = _seed_shaped_pitch(ctx.integrity)

    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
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
