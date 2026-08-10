"""Orient pack warnings for agent-apply sync pivot (S08)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from circleai.consent import propose_gate
from circleai.git_sor import GitSorAdapter
from circleai.models import Actor, ApprovalKind, DirtyReason, DirtyState, WorkOrderAction
from circleai.models.enums import PitchState
from circleai.models.envelopes import SuccessEnvelope
from circleai.models.plan import Pitch
from circleai.models.serde import load_manifest
from circleai.orientation.service import orient
from circleai.plan_integrity import PlanIntegrity
from circleai.workspace.store import WorkspaceStore
from circleai.workspace.verify import VerifyStatus, verify_pending_apply
from sync_test_helpers import apply_envelope, finish_envelope, seed_shaped_pitch, seed_sor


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


def _propose_bet_gate(
    workspace_store: WorkspaceStore,
    repo: Path,
) -> tuple[PlanIntegrity, int, SuccessEnvelope]:
    integrity = seed_sor(repo, workspace_store)
    revision = seed_shaped_pitch(repo, workspace_store, integrity)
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
) -> None:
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
) -> None:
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
) -> None:
    _, _, result = _propose_bet_gate(workspace_store, temp_git_repo)

    apply_envelope(temp_git_repo, result)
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
) -> None:
    _, revision, result = _propose_bet_gate(workspace_store, temp_git_repo)

    apply_envelope(temp_git_repo, result)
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

    bundle = GitSorAdapter(temp_git_repo).load()
    assert bundle.manifest.last_sor_sha is None


def test_next_mutator_embeds_pg_last_sor_sha_in_manifest(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    integrity, revision, result = _propose_bet_gate(workspace_store, temp_git_repo)

    apply_envelope(temp_git_repo, result)
    assert verify_pending_apply(temp_git_repo, workspace_store).status == VerifyStatus.CLEARED

    head_sha = _commit_circleai(temp_git_repo, f"circleai: propose_gate [{revision + 1}]")
    orient(temp_git_repo, workspace_store=workspace_store)

    draft = integrity.apply_soft_draft(
        lambda bundle: bundle.plan.pitches.update(
            {
                "p2": Pitch(
                    state=PitchState.INTENT,
                    queue_position=1,
                    problem="Catch-up draft",
                )
            }
        ),
        action="embed_last_sor_sha",
    )
    assert draft.ok is True
    assert draft.file_bundle is not None

    manifest_entry = next(
        entry for entry in draft.file_bundle if entry.path.endswith("manifest.json")
    )
    manifest = load_manifest(manifest_entry.content)
    assert manifest.last_sor_sha == head_sha

    finish_envelope(temp_git_repo, workspace_store, draft)
    reloaded = GitSorAdapter(temp_git_repo).load()
    assert reloaded.manifest.last_sor_sha == head_sha
