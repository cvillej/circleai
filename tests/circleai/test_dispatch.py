"""Tests for Dispatch control machine (C07)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import propose_gate, resolve_gate
from circleai.dispatch import (
    EmptyBacklogJudgment,
    after_complete_or_release,
    arm_dispatch,
    assert_start_requires_arm,
    project_empty_backlog,
    start_slice_armed,
)
from circleai.dispatch.errors import DispatchGuardError
from circleai.git_sor import GitSorAdapter
from circleai.models import (
    Actor,
    ApprovalKind,
    BetResolution,
    DecisionEventType,
    DirtyState,
    DispatchState,
    RejectionCode,
    SliceState,
)
from circleai.models.plan import SliceRecord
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
    return integrity


def _full_pitch_fields() -> PitchFields:
    return PitchFields(
        problem="Users cannot log in",
        approach="Add OAuth",
        rabbit_holes="Third-party rate limits",
        no_gos="No social login",
        done_when="Login works in staging",
    )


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


def _seed_active_pitch(integrity: PlanIntegrity, pitch_id: str = "p1") -> int:
    revision = _seed_shaped_pitch(integrity, pitch_id)
    result = propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id=pitch_id,
    )
    assert result.ok is True
    revision = integrity._load_bundle().manifest.revision
    result = resolve_gate(
        integrity,
        approval_id="bet-1",
        resolution=BetResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )
    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    return bundle.manifest.revision


def _seed_slices(integrity: PlanIntegrity, slice_ids: list[str]) -> None:
    def mutate(bundle) -> None:
        for index, slice_id in enumerate(slice_ids):
            bundle.plan.slices[slice_id] = SliceRecord(
                state=SliceState.OPEN,
                title=f"Slice {slice_id}",
                backlog_position=index,
            )
            if slice_id not in bundle.plan.backlog_order:
                bundle.plan.backlog_order.append(slice_id)

    integrity.apply_soft_draft(mutate, action="test")


def test_arm_dispatch_defaults_to_head_open_slice(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1", "s2"])

    result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
    )

    assert result.ok is True
    assert result.revision == revision + 1
    assert result.dirty == DirtyState.CLEAN

    bundle = integrity._load_bundle()
    assert bundle.plan.dispatch.state == DispatchState.DISPATCH_ARMED
    assert bundle.plan.dispatch.armed_slice_id == "s1"
    assert any(
        entry.event_type == DecisionEventType.ARM_DISPATCH.value
        and entry.payload == {"slice_id": "s1"}
        for entry in bundle.decisions.values()
    )


def test_arm_dispatch_non_head_open_slice(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1", "s2"])

    result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
        slice_id="s2",
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.dispatch.armed_slice_id == "s2"


def test_arm_dispatch_rejects_agent(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1"])

    result = arm_dispatch(
        integrity,
        actor=Actor.AGENT,
        expected_revision=revision,
    )

    assert result.ok is False
    assert result.code == RejectionCode.ILLEGAL_ACTOR


def test_arm_dispatch_rejects_blocking_approval(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1"])

    propose_gate(
        integrity,
        kind=ApprovalKind.SHIP,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="ship-1",
        target_pitch_id="p1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "blocking approval" in result.message


def test_arm_dispatch_allows_pending_adr_gate(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1"])

    propose_gate(
        integrity,
        kind=ApprovalKind.ADR_CREATE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="adr-1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
    )

    assert result.ok is True
    assert integrity._load_bundle().plan.dispatch.state == DispatchState.DISPATCH_ARMED


def test_arm_dispatch_cancel_disarm(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1"])

    arm_result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
    )
    assert arm_result.ok is True
    revision = integrity._load_bundle().manifest.revision

    result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
        cancel=True,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    assert bundle.plan.dispatch.armed_slice_id is None
    assert any(
        entry.event_type == DecisionEventType.ARM_DISPATCH.value
        and entry.payload == {"cancel": True}
        for entry in bundle.decisions.values()
    )


def test_assert_start_requires_arm_rejects_without_arm(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1"])
    plan = integrity._load_bundle().plan

    with pytest.raises(DispatchGuardError, match="dispatch_armed"):
        assert_start_requires_arm(plan, "s1")
    assert start_slice_armed(plan, "s1") is False


def test_assert_start_requires_arm_accepts_matching_arm(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1"])

    arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
    )
    plan = integrity._load_bundle().plan

    assert_start_requires_arm(plan, "s1")
    assert start_slice_armed(plan, "s1") is True


def test_project_empty_backlog_typed_outcomes(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    _seed_active_pitch(integrity)
    plan = integrity._load_bundle().plan

    state = project_empty_backlog(plan, judgment=EmptyBacklogJudgment.FILL_GAP)
    assert state == DispatchState.EMPTY_BACKLOG_FILL_GAP
    assert plan.dispatch.state == DispatchState.EMPTY_BACKLOG_FILL_GAP

    plan.dispatch.state = DispatchState.AWAIT_DISPATCH
    state = project_empty_backlog(plan, judgment=EmptyBacklogJudgment.READY_TO_SHIP)
    assert state == DispatchState.EMPTY_BACKLOG_READY_TO_SHIP

    plan.dispatch.state = DispatchState.AWAIT_DISPATCH
    state = project_empty_backlog(plan, judgment=EmptyBacklogJudgment.NEEDS_REPLAN)
    assert state == DispatchState.EMPTY_BACKLOG_NEEDS_REPLAN


def test_project_empty_backlog_never_idle_no_bet_with_active_pitch(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    _seed_active_pitch(integrity)
    plan = integrity._load_bundle().plan

    project_empty_backlog(plan, judgment=EmptyBacklogJudgment.FILL_GAP)
    assert plan.dispatch.state != DispatchState.IDLE_NO_BET


def test_after_complete_or_release_never_leaves_armed(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1"])

    arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
    )
    plan = integrity._load_bundle().plan
    assert plan.dispatch.state == DispatchState.DISPATCH_ARMED

    after_complete_or_release(plan)
    assert plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    assert plan.dispatch.armed_slice_id is None
    assert plan.dispatch.state != DispatchState.DISPATCH_ARMED


def test_after_complete_or_release_empty_backlog_projects_typed_outcome(
    temp_git_repo: Path,
) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_slices(integrity, ["s1"])

    arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
    )
    plan = integrity._load_bundle().plan
    plan.backlog_order.clear()

    after_complete_or_release(plan, empty_judgment=EmptyBacklogJudgment.READY_TO_SHIP)
    assert plan.dispatch.state == DispatchState.EMPTY_BACKLOG_READY_TO_SHIP
    assert plan.dispatch.armed_slice_id is None
