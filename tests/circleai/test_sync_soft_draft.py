"""Soft-draft agent-apply contract tests (S06 / T1)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.betting import PitchFields, pitch_upsert
from circleai.git_sor import GitSorAdapter
from circleai.git_sor.paths import circleai_root
from circleai.models import DirtyState
from circleai.models.envelopes import SuccessEnvelope
from circleai.models.serde import load_plan
from circleai.models.sync import ApplyMode
from circleai.plan_integrity import PlanIntegrity
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import handle_pitch_upsert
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


def apply_file_bundle(repo_root: Path, envelope: SuccessEnvelope) -> None:
    assert envelope.file_bundle is not None
    for entry in envelope.file_bundle:
        path = repo_root / entry.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry.content, encoding="utf-8")


def test_t1_soft_draft_pitch_upsert_returns_bundle_without_tree_write(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    _commit_readme(temp_git_repo)
    before = _circleai_snapshot(temp_git_repo)

    integrity = PlanIntegrity(
        GitSorAdapter(temp_git_repo),
        workspace_store=workspace_store,
    )
    result = pitch_upsert(
        integrity,
        pitch_id="p1",
        queue_position=0,
        fields=PitchFields(problem="Draft pitch"),
    )

    assert result.ok is True
    assert isinstance(result, SuccessEnvelope)
    assert result.file_bundle
    assert result.pending_apply is True
    assert result.apply_mode == ApplyMode.SOFT_DRAFT
    assert result.revision == 0
    assert result.dirty == DirtyState.DRAFT_LOCAL
    assert result.commit_reminder is not None
    assert "No SOR commit required yet" in result.commit_reminder
    assert result.suggested_commit_message is None
    assert _circleai_snapshot(temp_git_repo) == before

    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    pending = workspace_store.get_pending_apply(workspace.id)
    assert pending is not None
    assert pending.apply_mode == ApplyMode.SOFT_DRAFT.value
    assert pending.action == "pitch_upsert"

    apply_file_bundle(temp_git_repo, result)
    outcome = verify_pending_apply(temp_git_repo, workspace_store)

    assert outcome.status == VerifyStatus.CLEARED
    assert workspace_store.get_pending_apply(workspace.id) is None
    plan = load_plan((temp_git_repo / ".circleai" / "plan.json").read_text(encoding="utf-8"))
    assert plan.dirty == DirtyState.DRAFT_LOCAL
    assert "p1" in plan.pitches


def test_soft_draft_flag_off_still_writes_tree(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    integrity = PlanIntegrity(GitSorAdapter(temp_git_repo))

    result = pitch_upsert(
        integrity,
        pitch_id="p1",
        queue_position=0,
        fields=PitchFields(problem="Draft pitch"),
    )

    assert result.ok is True
    assert result.file_bundle is None
    assert result.pending_apply is False
    plan_file = temp_git_repo / ".circleai" / "plan.json"
    assert plan_file.is_file()
    plan = load_plan(plan_file.read_text(encoding="utf-8"))
    assert "p1" in plan.pitches


def test_pitch_upsert_handler_serializes_apply_fields(
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    _commit_readme(temp_git_repo)
    ctx = TransitionContext.from_repo(temp_git_repo)

    response = handle_pitch_upsert(
        ctx,
        actor="agent",
        pitch_id="p1",
        queue_position=0,
        fields={"problem": "Draft pitch"},
    )

    assert response["ok"] is True
    assert response["pending_apply"] is True
    assert response["apply_mode"] == ApplyMode.SOFT_DRAFT.value
    assert response["file_bundle"]
    assert response["bundle_hash"]
    assert response["commit_reminder"]
    assert response["dirty"] == DirtyState.DRAFT_LOCAL.value
    assert response["work_order"] is not None
    assert _circleai_snapshot(temp_git_repo) == {}
