"""Tests for PlanIntegrity Dirty machine and mutator transactions (C03)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.git_sor import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.paths import pitch_path, plan_path
from circleai.models import Actor, DirtyReason, DirtyState, RejectionCode, WorkOrderAction
from circleai.models.enums import PitchState
from circleai.models.plan import Pitch
from circleai.models.sync import ApplyMode
from circleai.plan_integrity import PlanIntegrity
from circleai.workspace.store import WorkspaceStore
from circleai.workspace.verify import VerifyStatus, verify_pending_apply
from sync_test_helpers import (
    apply_envelope,
    finish,
    finish_envelope,
    integrity_with_store,
    seed_sor,
    write_tree_legacy,
)


def _integrity(repo: Path, store: WorkspaceStore) -> PlanIntegrity:
    return integrity_with_store(repo, store)


def _workspace_id(store: WorkspaceStore, repo: Path):
    return store.get_or_create_workspace(repo).id


def _pg_plan(store: WorkspaceStore, repo: Path):
    return store.get_plan(_workspace_id(store, repo))


def _pending(store: WorkspaceStore, repo: Path):
    return store.get_pending_apply(_workspace_id(store, repo))


def _plan_tree_bytes(repo: Path) -> bytes:
    plan_file = plan_path(repo)
    return plan_file.read_bytes() if plan_file.is_file() else b""


def _circleai_tree_snapshot(repo: Path) -> dict[str, bytes]:
    circleai = repo / ".circleai"
    if not circleai.is_dir():
        return {}
    return {
        str(path.relative_to(repo)): path.read_bytes()
        for path in circleai.rglob("*")
        if path.is_file()
    }


def test_soft_draft_sets_draft_local_without_revision_bump(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    from sync_test_helpers import commit_readme

    commit_readme(temp_git_repo)
    integrity = _integrity(temp_git_repo, workspace_store)

    result = integrity.apply_soft_draft(
        lambda bundle: bundle.plan.pitches.update(
            {
                "p1": Pitch(
                    state=PitchState.INTENT,
                    queue_position=0,
                    problem="Draft pitch",
                )
            }
        ),
        action="test",
    )

    assert result.ok is True
    assert result.dirty == DirtyState.DRAFT_LOCAL
    assert result.revision == 0
    assert result.file_bundle is not None

    finish_envelope(temp_git_repo, workspace_store, result)

    reloaded = integrity._load_bundle()
    assert reloaded.plan.dirty == DirtyState.DRAFT_LOCAL
    assert reloaded.manifest.revision == 0
    assert "p1" in reloaded.plan.pitches


def test_durable_mutator_advances_revision_and_commits(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)

    result = integrity.run_durable_mutator(
        action="pitch_upsert",
        expected_revision=1,
        mutate=lambda bundle: bundle.plan.pitch_queue.append("p1"),
    )

    assert result.ok is True
    assert result.revision == 2
    assert result.dirty == DirtyState.CLEAN
    assert result.apply_mode == ApplyMode.DURABLE_TRANSITION

    finish_envelope(temp_git_repo, workspace_store, result)

    reloaded = integrity._load_bundle()
    assert reloaded.manifest.revision == 2
    assert reloaded.plan.dirty == DirtyState.CLEAN
    assert reloaded.plan.pitch_queue == ["p1"]

    log = subprocess.run(
        ["git", "log", "--oneline"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "circleai: pitch_upsert [2]" in log.stdout


def test_stale_revision_sets_conflict_and_orient_reload(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    tree_before = _circleai_tree_snapshot(temp_git_repo)

    result = integrity.run_durable_mutator(
        action="noop",
        expected_revision=0,
        mutate=lambda bundle: bundle.plan.pitch_queue.append("blocked"),
    )

    assert result.ok is False
    assert result.code == RejectionCode.REVISION_MISMATCH
    assert result.dirty == DirtyState.CONFLICT
    assert result.dirty_reason == DirtyReason.STALE_REVISION
    assert result.work_order is not None
    assert result.work_order.action == WorkOrderAction.ORIENT_RELOAD

    plan_row = _pg_plan(workspace_store, temp_git_repo)
    assert plan_row is not None
    assert plan_row.dirty == DirtyState.CONFLICT.value
    assert plan_row.dirty_reason == DirtyReason.STALE_REVISION.value
    assert _pending(workspace_store, temp_git_repo) is None
    assert _circleai_tree_snapshot(temp_git_repo) == tree_before

    reloaded = integrity._load_bundle()
    assert reloaded.plan.pitch_queue == []
    assert reloaded.manifest.revision == 1


def test_merge_conflict_sets_fix_tree_work_order(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    plan_before = _plan_tree_bytes(temp_git_repo)
    conflict_file = temp_git_repo / ".circleai" / "pitches" / "conflict.md"
    conflict_file.parent.mkdir(parents=True, exist_ok=True)
    conflict_file.write_text(
        "<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> branch\n",
        encoding="utf-8",
    )

    result = integrity.run_durable_mutator(
        action="noop",
        expected_revision=1,
        mutate=lambda bundle: None,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert result.dirty == DirtyState.CONFLICT
    assert result.dirty_reason == DirtyReason.MERGE_CONFLICT
    assert result.work_order is not None
    assert result.work_order.action == WorkOrderAction.FIX_TREE

    plan_row = _pg_plan(workspace_store, temp_git_repo)
    assert plan_row is not None
    assert plan_row.dirty == DirtyState.CONFLICT.value
    assert plan_row.dirty_reason == DirtyReason.MERGE_CONFLICT.value
    assert _pending(workspace_store, temp_git_repo) is None
    assert _plan_tree_bytes(temp_git_repo) == plan_before


def test_mutator_callback_failure_leaves_transition_pending(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    tree_before = _circleai_tree_snapshot(temp_git_repo)

    def _fail(_bundle: RepoPlanBundle) -> None:
        raise RuntimeError("simulated failure")

    result = integrity.run_durable_mutator(
        action="fail",
        expected_revision=1,
        mutate=_fail,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert result.dirty == DirtyState.TRANSITION_PENDING
    assert result.dirty_reason == DirtyReason.TRANSITION_FAILED
    assert result.work_order is not None
    assert result.work_order.action == WorkOrderAction.RETRY_TRANSITION
    assert result.revision == 1

    plan_row = _pg_plan(workspace_store, temp_git_repo)
    assert plan_row is not None
    assert plan_row.dirty == DirtyState.TRANSITION_PENDING.value
    assert plan_row.dirty_reason == DirtyReason.TRANSITION_FAILED.value
    assert _pending(workspace_store, temp_git_repo) is None
    assert _circleai_tree_snapshot(temp_git_repo) == tree_before


def test_transition_pending_blocks_new_durable_begin(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)

    def _fail(_bundle: RepoPlanBundle) -> None:
        raise RuntimeError("simulated failure")

    failed = integrity.run_durable_mutator(
        action="fail",
        expected_revision=1,
        mutate=_fail,
    )
    assert failed.ok is False
    assert failed.dirty_reason == DirtyReason.TRANSITION_FAILED

    result = integrity.run_durable_mutator(
        action="blocked",
        expected_revision=1,
        mutate=lambda bundle: None,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert result.dirty_reason == DirtyReason.TRANSITION_FAILED


def test_draft_local_does_not_block_durable_mutator(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.DRAFT_LOCAL
    write_tree_legacy(temp_git_repo, bundle)
    workspace_store.rehydrate_from_repo(temp_git_repo)

    result = integrity.run_durable_mutator(
        action="commit_draft",
        expected_revision=1,
        mutate=lambda bundle: bundle.plan.pitch_queue.append("committed"),
    )

    assert result.ok is True
    finish_envelope(temp_git_repo, workspace_store, result)
    assert result.revision == 2
    assert result.dirty == DirtyState.CLEAN


def test_retry_allows_transition_pending_to_complete(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.TRANSITION_PENDING
    bundle.plan.dirty_reason = DirtyReason.TRANSITION_FAILED
    bundle.plan.recovery = {
        "action": "fail",
        "from_revision": 1,
        "steps": ["retry"],
    }
    bundle.plan.pitch_queue = ["pending"]
    write_tree_legacy(temp_git_repo, bundle)
    workspace_store.rehydrate_from_repo(temp_git_repo)

    result = integrity.run_durable_mutator(
        action="retry",
        expected_revision=1,
        is_retry=True,
        mutate=lambda bundle: None,
    )

    assert result.ok is True
    finish_envelope(temp_git_repo, workspace_store, result)
    assert result.revision == 2
    assert result.dirty == DirtyState.CLEAN


def test_fix_tree_rejects_agent(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.CONFLICT
    bundle.plan.dirty_reason = DirtyReason.MERGE_CONFLICT
    write_tree_legacy(temp_git_repo, bundle)
    workspace_store.rehydrate_from_repo(temp_git_repo)

    result = integrity.fix_tree(actor=Actor.AGENT)

    assert result.ok is False
    assert result.code == RejectionCode.ILLEGAL_ACTOR


def test_fix_tree_human_clears_conflict_and_commits(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.CONFLICT
    bundle.plan.dirty_reason = DirtyReason.MERGE_CONFLICT
    write_tree_legacy(temp_git_repo, bundle)
    workspace_store.rehydrate_from_repo(temp_git_repo)

    result = integrity.fix_tree(actor=Actor.HUMAN)
    assert result.ok is True
    assert result.file_bundle is not None
    finish(temp_git_repo, workspace_store, result)

    reloaded = integrity._load_bundle()
    assert reloaded.plan.dirty == DirtyState.CLEAN
    assert reloaded.manifest.revision == 2


def test_apply_failed_blocks_mutator_until_fixed(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    result = integrity.apply_soft_draft(
        lambda bundle: bundle.plan.pitches.update(
            {
                "p1": Pitch(
                    state=PitchState.INTENT,
                    queue_position=0,
                    problem="Draft pitch",
                )
            }
        ),
        action="test",
    )
    assert result.ok is True
    # Apply only manifest, skip plan.json
    assert result.file_bundle is not None
    manifest_only = [entry for entry in result.file_bundle if entry.path.endswith("manifest.json")]
    apply_envelope(temp_git_repo, result.model_copy(update={"file_bundle": manifest_only}))

    blocked = integrity.run_durable_mutator(
        action="blocked",
        expected_revision=1,
        mutate=lambda bundle: None,
    )
    assert blocked.ok is False
    assert blocked.dirty_reason == DirtyReason.APPLY_FAILED

    finish_envelope(temp_git_repo, workspace_store, result)
    assert verify_pending_apply(temp_git_repo, workspace_store).status == VerifyStatus.NOOP
