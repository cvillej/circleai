"""Empty RepoPlan factory tests."""

from circleai.models import (
    DirtyState,
    DispatchState,
    empty_repo_plan,
)


def test_empty_repo_plan_revision_zero() -> None:
    manifest, _plan = empty_repo_plan()
    assert manifest.revision == 0
    assert manifest.last_sor_sha is None
    assert manifest.content_hashes == {}
    assert manifest.indexes.pitch_ids == []


def test_empty_repo_plan_clean_idle_state() -> None:
    _, plan = empty_repo_plan()
    assert plan.dirty == DirtyState.CLEAN
    assert plan.dirty_reason is None
    assert plan.pitch_queue == []
    assert plan.pitches == {}
    assert plan.dispatch.state == DispatchState.IDLE_NO_BET
    assert plan.dispatch.armed_slice_id is None
    assert plan.slices == {}
    assert plan.backlog_order == []
    assert plan.session_claim is None
    assert plan.approvals_index == []
    assert plan.adrs_index == []
