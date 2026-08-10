"""Unit tests for PlanAuditor SOR invariant checks (T01)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from circleai.git_sor.adapter import GitSorAdapter
from circleai.models.enums import (
    DispatchState,
    PitchState,
    SliceState,
)
from circleai.models.plan import Pitch, SessionClaim, SliceRecord
from circleai.plan_audit import PlanAuditor
from circleai.workspace.store import WorkspaceStore
from contract_helpers import seed_active_pitch, seed_backlog, seed_sor
from sync_test_helpers import rehydrate_store, write_tree_legacy


def _load(repo: Path):
    return GitSorAdapter(repo).load()


def _write(repo: Path, store: WorkspaceStore, bundle) -> None:
    write_tree_legacy(repo, bundle)
    rehydrate_store(repo, store)


def _checks(report) -> set[str]:
    return {v.check for v in report.violations}


def test_empty_plan_is_clean(temp_git_repo: Path) -> None:
    report = PlanAuditor(temp_git_repo).audit()
    assert report.ok
    PlanAuditor(temp_git_repo).assert_clean()


def test_seeded_active_pitch_and_backlog_is_clean(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)

    report = PlanAuditor(temp_git_repo).audit()
    assert report.ok
    PlanAuditor(temp_git_repo).assert_clean()


def test_two_active_pitches_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store, pitch_id="p1")

    bundle = _load(temp_git_repo)
    bundle.plan.pitches["p2"] = Pitch(state=PitchState.ACTIVE, queue_position=1)
    bundle.plan.pitch_queue.append("p2")
    _write(temp_git_repo, workspace_store, bundle)

    report = PlanAuditor(temp_git_repo).audit()
    assert not report.ok
    assert "at_most_one_active_pitch" in _checks(report)


def test_two_claimed_slices_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store, slice_ids=["s1", "s2"])

    bundle = _load(temp_git_repo)
    now = datetime.now(tz=UTC)
    bundle.plan.slices["s1"].state = SliceState.CLAIMED
    bundle.plan.slices["s2"].state = SliceState.CLAIMED
    bundle.plan.session_claim = SessionClaim(
        slice_id="s1",
        holder="agent-1",
        claimed_at=now,
        expires_at=now + timedelta(hours=1),
    )
    bundle.plan.dispatch.state = DispatchState.SESSION_ACTIVE
    _write(temp_git_repo, workspace_store, bundle)

    report = PlanAuditor(temp_git_repo).audit()
    assert not report.ok
    assert "at_most_one_claim" in _checks(report)


def test_dispatch_armed_without_target_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)

    bundle = _load(temp_git_repo)
    bundle.plan.dispatch.state = DispatchState.DISPATCH_ARMED
    bundle.plan.dispatch.armed_slice_id = None
    _write(temp_git_repo, workspace_store, bundle)

    report = PlanAuditor(temp_git_repo).audit()
    assert not report.ok
    assert "dispatch_consistent" in _checks(report)


def test_unknown_backlog_id_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)

    bundle = _load(temp_git_repo)
    bundle.plan.backlog_order.append("missing-slice")
    _write(temp_git_repo, workspace_store, bundle)

    report = PlanAuditor(temp_git_repo).audit()
    assert not report.ok
    assert "backlog_order_valid" in _checks(report)


def test_approval_index_file_mismatch_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)

    bundle = _load(temp_git_repo)
    bundle.plan.approvals_index.append("orphan-approval")
    _write(temp_git_repo, workspace_store, bundle)

    report = PlanAuditor(temp_git_repo).audit()
    assert not report.ok
    assert "approval_files_match_index" in _checks(report)


def test_negative_revision_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)

    bundle = _load(temp_git_repo)
    bundle.manifest.revision = -1
    _write(temp_git_repo, workspace_store, bundle)

    report = PlanAuditor(temp_git_repo).audit()
    assert not report.ok
    assert "revision_non_negative" in _checks(report)


def test_assert_clean_raises_with_violations(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)

    bundle = _load(temp_git_repo)
    bundle.manifest.revision = -1
    _write(temp_git_repo, workspace_store, bundle)

    with pytest.raises(AssertionError, match="revision_non_negative"):
        PlanAuditor(temp_git_repo).assert_clean()


def test_idle_no_bet_with_active_pitch_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)

    bundle = _load(temp_git_repo)
    bundle.plan.dispatch.state = DispatchState.IDLE_NO_BET
    _write(temp_git_repo, workspace_store, bundle)

    report = PlanAuditor(temp_git_repo).audit()
    assert not report.ok
    assert "dispatch_consistent" in _checks(report)


def test_claimed_slice_without_session_claim_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)

    bundle = _load(temp_git_repo)
    bundle.plan.slices["s1"].state = SliceState.CLAIMED
    bundle.plan.session_claim = None
    bundle.plan.dispatch.state = DispatchState.AWAIT_DISPATCH
    _write(temp_git_repo, workspace_store, bundle)

    report = PlanAuditor(temp_git_repo).audit()
    assert not report.ok
    assert "slice_states_valid" in _checks(report)
