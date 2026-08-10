"""Orient pack warnings for agent-apply sync pivot (S08)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import propose_gate
from circleai.git_sor import GitSorAdapter
from circleai.models import Actor, ApprovalKind, DirtyReason, DirtyState, WorkOrderAction
from circleai.models.envelopes import SuccessEnvelope
from circleai.orientation.service import orient
from circleai.plan_integrity import PlanIntegrity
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


def _commit_circleai(repo: Path, message: str) -> str:
    subprocess.run(["git", "add", ".circleai"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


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


def _propose_bet_gate(
    workspace_store: WorkspaceStore,
    repo: Path,
) -> tuple[PlanIntegrity, int, object]:
    legacy = PlanIntegrity(GitSorAdapter(repo))
    _seed_sor(legacy)
    revision = _seed_shaped_pitch(legacy)
    integrity = PlanIntegrity(GitSorAdapter(repo), workspace_store=workspace_store)
    result = propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id="p1",
    )
    assert result.ok is True
    return integrity, revision, result


def test_orient_pending_apply_without_file_apply(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _commit_readme(temp_git_repo)
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    _propose_bet_gate(workspace_store, temp_git_repo)

    envelope = orient(temp_git_repo, workspace_store=workspace_store)

    assert envelope.work_order is not None
    assert envelope.dirty == DirtyState.CONFLICT
    assert envelope.dirty_reason == DirtyReason.APPLY_FAILED
    assert envelope.work_order.action == WorkOrderAction.ORIENT_RELOAD
    assert envelope.work_order.recovery is not None
    assert any(".circleai/" in step or "plan.json" in step for step in envelope.work_order.recovery)
    assert envelope.work_order.warnings is not None
    assert any(
        warning.startswith("pending_apply: propose_gate ")
        for warning in envelope.work_order.warnings
    )


def test_orient_partial_apply_surfaces_apply_failed_recovery(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _commit_readme(temp_git_repo)
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    _, _, result = _propose_bet_gate(workspace_store, temp_git_repo)

    assert result.file_bundle is not None
    first = result.file_bundle[0]
    path = temp_git_repo / first.path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(first.content, encoding="utf-8")

    envelope = orient(temp_git_repo, workspace_store=workspace_store)

    assert envelope.dirty_reason == DirtyReason.APPLY_FAILED
    assert envelope.work_order is not None
    assert envelope.work_order.action == WorkOrderAction.ORIENT_RELOAD
    assert envelope.work_order.recovery is not None
    assert len(envelope.work_order.recovery) >= 2
    assert envelope.work_order.warnings is not None
    assert any("pending_apply:" in warning for warning in envelope.work_order.warnings)


def test_orient_uncommitted_sor_after_full_apply_without_commit(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _commit_readme(temp_git_repo)
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    _, _, result = _propose_bet_gate(workspace_store, temp_git_repo)

    apply_file_bundle(temp_git_repo, result)
    outcome = verify_pending_apply(temp_git_repo, workspace_store)
    assert outcome.status == VerifyStatus.CLEARED

    envelope = orient(temp_git_repo, workspace_store=workspace_store)

    assert envelope.dirty == DirtyState.CLEAN
    assert envelope.work_order is not None
    assert envelope.work_order.warnings is not None
    assert any("uncommitted_sor:" in warning for warning in envelope.work_order.warnings)
    assert not any("pending_apply:" in warning for warning in envelope.work_order.warnings)


def test_orient_syncs_last_sor_sha_after_sor_commit(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _commit_readme(temp_git_repo)
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    _, revision, result = _propose_bet_gate(workspace_store, temp_git_repo)

    apply_file_bundle(temp_git_repo, result)
    assert verify_pending_apply(temp_git_repo, workspace_store).status == VerifyStatus.CLEARED

    head_sha = _commit_circleai(temp_git_repo, f"circleai: propose_gate [{revision + 1}]")

    envelope = orient(temp_git_repo, workspace_store=workspace_store)

    assert envelope.work_order is not None
    assert envelope.work_order.warnings is not None
    assert not any("pending_apply:" in warning for warning in envelope.work_order.warnings)
    assert not any("uncommitted_sor:" in warning for warning in envelope.work_order.warnings)

    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    manifest_row = workspace_store.get_manifest(workspace.id)
    assert manifest_row is not None
    assert manifest_row.last_sor_sha == head_sha

    # Tree manifest.json stays stale until the next durable bundle; PG tracks HEAD.
    bundle = GitSorAdapter(temp_git_repo).load()
    assert bundle.manifest.last_sor_sha is None


def test_orient_flag_off_has_no_sync_warnings(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _commit_readme(temp_git_repo)
    monkeypatch.delenv("CIRCLEAI_AGENT_APPLY", raising=False)
    _propose_bet_gate(workspace_store, temp_git_repo)

    envelope = orient(temp_git_repo, workspace_store=workspace_store)

    assert envelope.work_order is not None
    warnings = envelope.work_order.warnings or []
    assert not any("pending_apply:" in warning for warning in warnings)
    assert not any("uncommitted_sor:" in warning for warning in warnings)
