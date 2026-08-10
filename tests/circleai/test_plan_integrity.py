"""Tests for PlanIntegrity Dirty machine and mutator transactions (C03)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

from circleai.git_sor import GitSorAdapter, SorCommitError
from circleai.models import Actor, DirtyReason, DirtyState, RejectionCode, WorkOrderAction
from circleai.models.enums import PitchState
from circleai.models.plan import Pitch
from circleai.plan_integrity import PlanIntegrity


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


def _integrity(repo: Path) -> PlanIntegrity:
    return PlanIntegrity(GitSorAdapter(repo_root=repo))


def _seed_sor(repo: Path, *, revision: int = 0) -> PlanIntegrity:
    _commit_readme(repo)
    integrity = _integrity(repo)
    result = integrity.run_durable_mutator(
        action="seed",
        expected_revision=revision,
        mutate=lambda bundle: None,
    )
    assert result.ok is True
    assert result.revision == revision + 1
    return integrity


def test_soft_draft_sets_draft_local_without_revision_bump(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    integrity = _integrity(temp_git_repo)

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

    reloaded = integrity._load_bundle()
    assert reloaded.plan.dirty == DirtyState.DRAFT_LOCAL
    assert reloaded.manifest.revision == 0
    assert "p1" in reloaded.plan.pitches


def test_durable_mutator_advances_revision_and_commits(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)

    result = integrity.run_durable_mutator(
        action="pitch_upsert",
        expected_revision=1,
        mutate=lambda bundle: bundle.plan.pitch_queue.append("p1"),
    )

    assert result.ok is True
    assert result.revision == 2
    assert result.dirty == DirtyState.CLEAN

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


def test_stale_revision_sets_conflict_and_orient_reload(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)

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

    reloaded = integrity._load_bundle()
    assert reloaded.plan.pitch_queue == []
    assert reloaded.manifest.revision == 1


def test_merge_conflict_sets_fix_tree_work_order(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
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


def test_sor_commit_failure_leaves_transition_pending(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)

    with patch.object(
        integrity._adapter,
        "sor_commit",
        side_effect=SorCommitError("simulated failure"),
    ):
        result = integrity.run_durable_mutator(
            action="fail",
            expected_revision=1,
            mutate=lambda bundle: bundle.plan.pitch_queue.append("pending"),
        )

    assert result.ok is False
    assert result.code == RejectionCode.SOR_COMMIT_FAILED
    assert result.dirty == DirtyState.TRANSITION_PENDING
    assert result.dirty_reason == DirtyReason.TRANSITION_FAILED
    assert result.work_order is not None
    assert result.work_order.action == WorkOrderAction.RETRY_TRANSITION
    assert result.revision == 1

    reloaded = integrity._load_bundle()
    assert reloaded.plan.dirty == DirtyState.TRANSITION_PENDING
    assert reloaded.manifest.revision == 1


def test_transition_pending_blocks_new_durable_begin(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.TRANSITION_PENDING
    bundle.plan.dirty_reason = DirtyReason.TRANSITION_FAILED
    integrity._adapter.write_working_tree(bundle)

    result = integrity.run_durable_mutator(
        action="blocked",
        expected_revision=1,
        mutate=lambda bundle: None,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED


def test_draft_local_does_not_block_durable_mutator(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.DRAFT_LOCAL
    integrity._adapter.write_working_tree(bundle)

    result = integrity.run_durable_mutator(
        action="commit_draft",
        expected_revision=1,
        mutate=lambda bundle: bundle.plan.pitch_queue.append("committed"),
    )

    assert result.ok is True
    assert result.revision == 2
    assert result.dirty == DirtyState.CLEAN


def test_retry_allows_transition_pending_to_complete(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.TRANSITION_PENDING
    bundle.plan.dirty_reason = DirtyReason.TRANSITION_FAILED
    bundle.plan.recovery = {
        "action": "fail",
        "from_revision": 1,
        "steps": ["retry"],
    }
    bundle.plan.pitch_queue = ["pending"]
    integrity._adapter.write_working_tree(bundle)

    result = integrity.run_durable_mutator(
        action="retry",
        expected_revision=1,
        is_retry=True,
        mutate=lambda bundle: None,
    )

    assert result.ok is True
    assert result.revision == 2
    assert result.dirty == DirtyState.CLEAN


def test_fix_tree_rejects_agent(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.CONFLICT
    bundle.plan.dirty_reason = DirtyReason.MERGE_CONFLICT
    integrity._adapter.write_working_tree(bundle)

    result = integrity.fix_tree(actor=Actor.AGENT)

    assert result.ok is False
    assert result.code == RejectionCode.ILLEGAL_ACTOR


def test_fix_tree_human_clears_conflict_and_commits(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.CONFLICT
    bundle.plan.dirty_reason = DirtyReason.MERGE_CONFLICT
    integrity._adapter.write_working_tree(bundle)

    result = integrity.fix_tree(actor=Actor.HUMAN)

    assert result.ok is True
    assert result.revision == 2
    assert result.dirty == DirtyState.CLEAN

    reloaded = integrity._load_bundle()
    assert reloaded.plan.dirty == DirtyState.CLEAN
    assert reloaded.manifest.revision == 2
