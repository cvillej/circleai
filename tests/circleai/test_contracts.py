"""C14 — End-to-end contract tests for SDLC user stories."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from circleai.workspace.store import WorkspaceStore

from circleai.betting import ReplanBetFields, pitch_upsert, replan_bet
from circleai.dispatch import EmptyBacklogJudgment, after_complete_or_release
from circleai.git_sor.adapter import GitSorAdapter
from circleai.git_sor.paths import adr_path
from circleai.host_enforcement.policy import validate_commit_policy
from circleai.issues.service import IssuesService
from circleai.models import (
    Actor,
    ApprovalKind,
    BetResolution,
    DirtyReason,
    DirtyState,
    DispatchState,
    FailFastSubtype,
    GateResolution,
    PitchState,
    RejectionCode,
    SliceState,
    WorkOrderAction,
)
from circleai.plan_integrity.dirty import stub_work_order
from circleai.plan_audit import IssuesAuditor, PlanAuditor
from circleai.models.plan import SessionClaim, SliceRecord
from circleai.transition_api.handlers import (
    handle_arm_dispatch,
    handle_complete_slice,
    handle_fail_fast,
    handle_issue_accept,
    handle_issue_complete,
    handle_issue_create,
    handle_orient,
    handle_propose_gate,
    handle_resolve_gate,
    handle_start_slice,
    handle_unblock,
)
from sync_test_helpers import finish_envelope, rehydrate_store, write_tree_legacy
from contract_helpers import (
    finish as finish_handler,
    arm,
    assert_dispatch_state,
    assert_pitch_state,
    assert_separate_product_and_sor_commits,
    full_pitch_fields,
    git_head_sha,
    product_commit,
    propose_bet_gate,
    seed_active_pitch,
    seed_backlog,
    seed_shaped_pitch,
    seed_sor,
    start,
)


@pytest.fixture(autouse=True)
def _assert_plan_consistent_after_contract(request: pytest.FixtureRequest, temp_git_repo: Path):
    """Autouse end-state audit after each C14 contract test."""
    yield
    if request.node.get_closest_marker("no_plan_audit"):
        return
    PlanAuditor(temp_git_repo).assert_clean()


@pytest.mark.parametrize(
    ("resolution", "expected_pitch", "expected_dispatch"),
    [
        (BetResolution.APPROVE, PitchState.ACTIVE, DispatchState.AWAIT_DISPATCH),
        (BetResolution.PASS, PitchState.SHAPED, DispatchState.IDLE_NO_BET),
        (BetResolution.RESHAPE, PitchState.INTENT, DispatchState.IDLE_NO_BET),
    ],
)
def test_contract_operator_confirms_bet(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    resolution: BetResolution,
    expected_pitch: PitchState,
    expected_dispatch: DispatchState,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_shaped_pitch(context, workspace_store)
    revision = propose_bet_gate(context, workspace_store)

    result = handle_resolve_gate(
        context,
        actor="human",
        expected_revision=revision,
        approval_id="bet-1",
        resolution=resolution.value,
    )
    finish_handler(context, workspace_store, result)

    assert result["ok"] is True
    assert_pitch_state(context, "p1", expected_pitch)
    assert_dispatch_state(context, expected_dispatch)
    assert context.integrity._load_bundle().plan.session_claim is None
    assert context.integrity._load_bundle().plan.dispatch.armed_slice_id is None


def test_contract_human_arms_agent_start_without_arm_rejected_complete_never_auto_arms(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)

    start_result = handle_start_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(context, workspace_store, start_result)
    assert start_result["ok"] is False
    assert start_result["code"] == RejectionCode.GUARD_FAILED.value

    arm_result = handle_arm_dispatch(context, actor="human", expected_revision=revision)
    finish_handler(context, workspace_store, arm_result)
    assert arm_result["ok"] is True
    revision = arm_result["revision"]

    start_result = handle_start_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(context, workspace_store, start_result)
    assert start_result["ok"] is True
    revision = start_result["revision"]

    product_sha = product_commit(temp_git_repo, "s1")
    revision_before = revision
    complete_result = handle_complete_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(context, workspace_store, complete_result)

    assert complete_result["ok"] is True
    orient_after_complete = handle_orient(context)
    assert orient_after_complete["work_order"]["action"] in {
        WorkOrderAction.AWAIT_DISPATCH.value,
        WorkOrderAction.READY_TO_SHIP.value,
        WorkOrderAction.FILL_GAP.value,
        WorkOrderAction.NEEDS_REPLAN.value,
    }
    assert_dispatch_state(
        context,
        DispatchState(context.integrity._load_bundle().plan.dispatch.state),
    )
    assert context.integrity._load_bundle().plan.dispatch.state != DispatchState.DISPATCH_ARMED
    assert_separate_product_and_sor_commits(
        temp_git_repo,
        product_sha=product_sha,
        revision_before=revision_before,
        revision_after=complete_result["revision"],
    )


def test_contract_shape_intent_to_shaped_orient_proposes_bet_no_auto_bet(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    finish_handler(
        context,
        workspace_store,
        pitch_upsert(
            context.integrity,
            pitch_id="p1",
            queue_position=0,
            fields=full_pitch_fields(),
        ),
    )
    assert_pitch_state(context, "p1", PitchState.INTENT)

    shaped = handle_orient(context)
    assert shaped["ok"] is True
    assert shaped["work_order"]["action"] != WorkOrderAction.PROPOSE_GATE.value

    revision = context.integrity._load_bundle().manifest.revision
    from circleai.betting import pitch_mark_shaped

    finish_handler(
        context,
        workspace_store,
        pitch_mark_shaped(context.integrity, pitch_id="p1", expected_revision=revision),
    )
    assert_pitch_state(context, "p1", PitchState.SHAPED)
    assert_dispatch_state(context, DispatchState.IDLE_NO_BET)

    orient_result = handle_orient(context)
    assert orient_result["ok"] is True
    assert orient_result["work_order"]["action"] == WorkOrderAction.PROPOSE_GATE.value
    assert orient_result["work_order"]["args"]["kind"] == ApprovalKind.BET.value
    assert orient_result["work_order"]["args"]["pitch_id"] == "p1"
    assert_dispatch_state(context, DispatchState.IDLE_NO_BET)


def test_contract_adr_propose_approve_reject_and_complete_has_no_adr_gate(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    reject_context = seed_sor(temp_git_repo, workspace_store)
    reject_revision = reject_context.integrity._load_bundle().manifest.revision
    propose_result = handle_propose_gate(
        reject_context,
        actor="agent",
        expected_revision=reject_revision,
        kind=ApprovalKind.ADR_CREATE.value,
        approval_id="adr-reject",
        draft={"title": "Rejected", "decision": "No"},
    )
    finish_handler(reject_context, workspace_store, propose_result)
    reject_revision = reject_context.integrity._load_bundle().manifest.revision
    reject_result = handle_resolve_gate(
        reject_context,
        actor="human",
        expected_revision=reject_revision,
        approval_id="adr-reject",
        resolution=GateResolution.REJECT.value,
    )
    finish_handler(reject_context, workspace_store, reject_result)
    assert reject_result["ok"] is True
    assert not adr_path(temp_git_repo, "adr-reject").exists()

    revision = reject_context.integrity._load_bundle().manifest.revision
    propose_result = handle_propose_gate(
        reject_context,
        actor="agent",
        expected_revision=revision,
        kind=ApprovalKind.ADR_CREATE.value,
        approval_id="adr-1",
        draft={
            "title": "Use Postgres",
            "decision": "Adopt Postgres for issues",
        },
    )
    finish_handler(reject_context, workspace_store, propose_result)
    assert propose_result["ok"] is True
    revision = propose_result["revision"]
    assert not adr_path(temp_git_repo, "adr-1").exists()

    approve_result = handle_resolve_gate(
        reject_context,
        actor="human",
        expected_revision=revision,
        approval_id="adr-1",
        resolution=GateResolution.APPROVE.value,
    )
    finish_handler(reject_context, workspace_store, approve_result)
    assert approve_result["ok"] is True
    assert adr_path(temp_git_repo, "adr-1").exists()

    revision = seed_active_pitch(reject_context, workspace_store)
    seed_backlog(reject_context, workspace_store)
    revision = arm(reject_context, workspace_store, revision)
    revision = start(reject_context, workspace_store, revision)
    product_sha = product_commit(temp_git_repo, "s1")
    complete_result = handle_complete_slice(
        reject_context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(reject_context, workspace_store, complete_result)
    assert complete_result["ok"] is True
    assert product_sha != git_head_sha(temp_git_repo)


def test_contract_one_slice_handshake_separate_sor_commit_and_revision_bump(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)
    revision = context.integrity._load_bundle().manifest.revision

    arm_result = handle_arm_dispatch(context, actor="human", expected_revision=revision)
    finish_handler(context, workspace_store, arm_result)
    assert arm_result["ok"] is True
    revision = arm_result["revision"]

    start_result = handle_start_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(context, workspace_store, start_result)
    assert start_result["ok"] is True
    revision = start_result["revision"]

    product_sha = product_commit(temp_git_repo, "s1")
    revision_before = revision
    complete_result = handle_complete_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(context, workspace_store, complete_result)

    assert complete_result["ok"] is True
    assert context.integrity._load_bundle().plan.slices["s1"].state == SliceState.DONE
    assert_separate_product_and_sor_commits(
        temp_git_repo,
        product_sha=product_sha,
        revision_before=revision_before,
        revision_after=complete_result["revision"],
    )


@pytest.mark.parametrize(
    ("judgment", "expected_action"),
    [
        (EmptyBacklogJudgment.FILL_GAP, WorkOrderAction.FILL_GAP),
        (EmptyBacklogJudgment.READY_TO_SHIP, WorkOrderAction.READY_TO_SHIP),
        (EmptyBacklogJudgment.NEEDS_REPLAN, WorkOrderAction.NEEDS_REPLAN),
    ],
)
def test_contract_empty_backlog_typed_outcomes(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    judgment: EmptyBacklogJudgment,
    expected_action: WorkOrderAction,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)

    def mutate(bundle) -> None:
        after_complete_or_release(bundle.plan, empty_judgment=judgment)

    finish_envelope(temp_git_repo, workspace_store, context.integrity.apply_soft_draft(mutate, action="test"))

    orient_result = handle_orient(context)
    assert orient_result["ok"] is True
    assert orient_result["work_order"]["action"] == expected_action.value
    assert context.integrity._load_bundle().plan.dispatch.state != DispatchState.IDLE_NO_BET


def test_contract_fail_fast_abandon_to_open(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)
    revision = arm(context, workspace_store, revision)
    revision = start(context, workspace_store, revision)

    abandon_result = handle_fail_fast(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        subtype=FailFastSubtype.ABANDON_CLAIM.value,
        session_id="agent-1",
        abandon_outcome="open",
    )
    finish_handler(context, workspace_store, abandon_result)
    assert abandon_result["ok"] is True
    assert context.integrity._load_bundle().plan.slices["s1"].state == SliceState.OPEN
    assert_dispatch_state(context, DispatchState.AWAIT_DISPATCH)


def test_contract_fail_fast_split_slice(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)
    revision = arm(context, workspace_store, revision)
    revision = start(context, workspace_store, revision)
    split_result = handle_fail_fast(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        subtype=FailFastSubtype.SPLIT_SLICE.value,
        session_id="agent-1",
        split_children=[
            {"slice_id": "s1a", "title": "Part A"},
            {"slice_id": "s1b", "title": "Part B"},
        ],
    )
    finish_handler(context, workspace_store, split_result)
    assert split_result["ok"] is True
    plan = context.integrity._load_bundle().plan
    assert plan.slices["s1"].state == SliceState.SUPERSEDED
    assert plan.backlog_order == ["s1a", "s1b"]


def test_contract_fail_fast_blocked_and_unblock(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)
    revision = arm(context, workspace_store, revision)
    revision = start(context, workspace_store, revision)
    blocked_result = handle_fail_fast(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        subtype=FailFastSubtype.BLOCKED.value,
        session_id="agent-1",
        blocked_reason="waiting on API",
    )
    finish_handler(context, workspace_store, blocked_result)
    assert blocked_result["ok"] is True
    revision = context.integrity._load_bundle().manifest.revision
    assert context.integrity._load_bundle().plan.slices["s1"].state == SliceState.BLOCKED

    unblock_result = handle_unblock(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
    )
    finish_handler(context, workspace_store, unblock_result)
    assert unblock_result["ok"] is True
    assert context.integrity._load_bundle().plan.slices["s1"].state == SliceState.OPEN


def test_contract_replan_bet_supersedes_unfinished_completed_immutable(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store, ["s1", "s2"])

    def mark_done(bundle) -> None:
        bundle.plan.slices["s2"] = SliceRecord(
            state=SliceState.DONE,
            title="Done slice",
            evidence_sha="abc123",
        )

    finish_envelope(temp_git_repo, workspace_store, context.integrity.apply_soft_draft(mark_done, action="test"))

    result = replan_bet(
        context.integrity,
        pitch_id="p1",
        expected_revision=revision,
        fields=ReplanBetFields(problem="Revised problem"),
        actor=Actor.AGENT,
    )
    finish_envelope(temp_git_repo, workspace_store, result)
    assert result.ok is True
    plan = context.integrity._load_bundle().plan
    assert plan.slices["s1"].state == SliceState.SUPERSEDED
    assert plan.slices["s2"].state == SliceState.DONE
    assert plan.backlog_order == []
    assert_dispatch_state(context, DispatchState.AWAIT_DISPATCH)


def test_contract_idle_no_bet_rejects_arm_start_and_hook_rejects_non_hygiene(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = context.integrity._load_bundle().manifest.revision

    arm_result = handle_arm_dispatch(context, actor="human", expected_revision=revision)
    finish_handler(context, workspace_store, arm_result)
    assert arm_result["ok"] is False

    start_result = handle_start_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(context, workspace_store, start_result)
    assert start_result["ok"] is False

    hook_result = validate_commit_policy(
        message="feature work",
        changed_files=["src/foo.py"],
        plan=None,
    )
    assert hook_result.ok is False
    assert hook_result.code == "non_hygiene_no_bet"


@pytest.mark.parametrize(
    ("dirty_reason", "expected_action"),
    [
        (DirtyReason.STALE_REVISION, WorkOrderAction.ORIENT_RELOAD),
        (DirtyReason.MERGE_CONFLICT, WorkOrderAction.FIX_TREE),
    ],
)
def test_contract_dirty_recovery_work_orders(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    dirty_reason: DirtyReason,
    expected_action: WorkOrderAction,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)

    if dirty_reason == DirtyReason.STALE_REVISION:
        result = context.integrity.run_durable_mutator(
            action="noop",
            expected_revision=0,
            mutate=lambda bundle: bundle.plan.pitch_queue.append("blocked"),
        )
    else:
        conflict_file = temp_git_repo / ".circleai" / "pitches" / "conflict.md"
        conflict_file.parent.mkdir(parents=True, exist_ok=True)
        conflict_file.write_text(
            "<<<<<<< HEAD\nours\n=======\ntheirs\n>>>>>>> branch\n",
            encoding="utf-8",
        )
        result = context.integrity.run_durable_mutator(
            action="noop",
            expected_revision=1,
            mutate=lambda bundle: None,
        )

    assert result.ok is False
    assert result.work_order is not None
    assert result.work_order.action == expected_action

    if dirty_reason == DirtyReason.STALE_REVISION:
        bundle = context.integrity._load_bundle()
        assert bundle.plan.dirty == DirtyState.CONFLICT
        assert bundle.plan.dirty_reason == DirtyReason.STALE_REVISION
        assert (
            stub_work_order(revision=bundle.manifest.revision, plan=bundle.plan).action
            == expected_action
        )


def test_contract_blocking_approval_wait_and_ship_close_bet(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_shaped_pitch(context, workspace_store)
    propose_result = handle_propose_gate(
        context,
        actor="agent",
        expected_revision=revision,
        kind=ApprovalKind.BET.value,
        approval_id="bet-1",
        target_pitch_id="p1",
    )
    finish_handler(context, workspace_store, propose_result)
    assert propose_result["ok"] is True

    wait_result = handle_orient(context)
    assert wait_result["work_order"]["action"] == WorkOrderAction.WAIT_FOR_APPROVAL.value

    revision = context.integrity._load_bundle().manifest.revision
    bet_resolve = handle_resolve_gate(
        context,
        actor="human",
        expected_revision=revision,
        approval_id="bet-1",
        resolution=BetResolution.APPROVE.value,
    )
    finish_handler(context, workspace_store, bet_resolve)
    assert bet_resolve["ok"] is True
    seed_backlog(context, workspace_store)
    revision = context.integrity._load_bundle().manifest.revision
    arm_result = handle_arm_dispatch(context, actor="human", expected_revision=revision)
    finish_handler(context, workspace_store, arm_result)
    assert arm_result["ok"] is True
    revision = arm_result["revision"]

    ship_propose = handle_propose_gate(
        context,
        actor="agent",
        expected_revision=revision,
        kind=ApprovalKind.SHIP.value,
        approval_id="ship-1",
        target_pitch_id="p1",
    )
    finish_handler(context, workspace_store, ship_propose)
    assert ship_propose["ok"] is True
    revision = ship_propose["revision"]

    arm_blocked = handle_arm_dispatch(context, actor="human", expected_revision=revision)
    finish_handler(context, workspace_store, arm_blocked)
    assert arm_blocked["ok"] is False

    ship_resolve = handle_resolve_gate(
        context,
        actor="human",
        expected_revision=revision,
        approval_id="ship-1",
        resolution=GateResolution.APPROVE.value,
    )
    finish_handler(context, workspace_store, ship_resolve)
    assert ship_resolve["ok"] is True
    assert_dispatch_state(context, DispatchState.IDLE_NO_BET)


def test_contract_cut_close_bet(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    cut_propose = handle_propose_gate(
        context,
        actor="agent",
        expected_revision=revision,
        kind=ApprovalKind.CUT.value,
        approval_id="cut-1",
        target_pitch_id="p1",
    )
    finish_handler(context, workspace_store, cut_propose)
    assert cut_propose["ok"] is True
    revision = cut_propose["revision"]
    cut_resolve = handle_resolve_gate(
        context,
        actor="human",
        expected_revision=revision,
        approval_id="cut-1",
        resolution=GateResolution.APPROVE.value,
    )
    finish_handler(context, workspace_store, cut_resolve)
    assert cut_resolve["ok"] is True
    assert_dispatch_state(context, DispatchState.IDLE_NO_BET)


def test_contract_expired_lease_reclaim_or_abandon_without_rearm(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)
    revision = arm(context, workspace_store, revision)
    start(context, workspace_store, revision)

    expired_at = datetime.now(tz=UTC) - timedelta(seconds=1)
    claimed_at = datetime.now(tz=UTC) - timedelta(hours=5)

    def expire_claim(bundle) -> None:
        bundle.plan.session_claim = SessionClaim(
            slice_id="s1",
            holder="agent-1",
            claimed_at=claimed_at,
            expires_at=expired_at,
        )

    finish_envelope(temp_git_repo, workspace_store, context.integrity.apply_soft_draft(expire_claim, action="test"))

    orient_result = handle_orient(context)
    assert orient_result["work_order"]["action"] == WorkOrderAction.RECLAIM_OR_ABANDON.value

    revision = context.integrity._load_bundle().manifest.revision
    reclaim_result = handle_start_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-2",
    )
    finish_handler(context, workspace_store, reclaim_result)
    assert reclaim_result["ok"] is True
    assert context.integrity._load_bundle().plan.slices["s1"].state == SliceState.CLAIMED
    assert context.integrity._load_bundle().plan.session_claim.holder == "agent-2"
    assert_dispatch_state(context, DispatchState.SESSION_ACTIVE)
    assert context.integrity._load_bundle().plan.dispatch.armed_slice_id is None


def test_contract_ship_leftovers_superseded(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store, ["s1", "s2"])
    ship_propose = handle_propose_gate(
        context,
        actor="agent",
        expected_revision=revision,
        kind=ApprovalKind.SHIP.value,
        approval_id="ship-1",
        target_pitch_id="p1",
    )
    finish_handler(context, workspace_store, ship_propose)
    revision = ship_propose["revision"]
    ship_resolve = handle_resolve_gate(
        context,
        actor="human",
        expected_revision=revision,
        approval_id="ship-1",
        resolution=GateResolution.APPROVE.value,
    )
    finish_handler(context, workspace_store, ship_resolve)
    assert ship_resolve["ok"] is True
    ship_plan = context.integrity._load_bundle().plan
    assert ship_plan.slices["s1"].state == SliceState.SUPERSEDED
    assert ship_plan.slices["s2"].state == SliceState.SUPERSEDED


def test_contract_cut_leftovers_mark_unfinished(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store, ["s1", "s2"])

    def mark_done(bundle) -> None:
        bundle.plan.slices["s2"] = SliceRecord(
            state=SliceState.DONE,
            title="Done slice",
            evidence_sha="abc123",
        )

    finish_envelope(temp_git_repo, workspace_store, context.integrity.apply_soft_draft(mark_done, action="test"))
    revision = context.integrity._load_bundle().manifest.revision
    cut_propose = handle_propose_gate(
        context,
        actor="agent",
        expected_revision=revision,
        kind=ApprovalKind.CUT.value,
        approval_id="cut-1",
        target_pitch_id="p1",
    )
    finish_handler(context, workspace_store, cut_propose)
    revision = cut_propose["revision"]
    cut_resolve = handle_resolve_gate(
        context,
        actor="human",
        expected_revision=revision,
        approval_id="cut-1",
        resolution=GateResolution.APPROVE.value,
    )
    finish_handler(context, workspace_store, cut_resolve)
    assert cut_resolve["ok"] is True
    cut_plan = context.integrity._load_bundle().plan
    assert cut_plan.slices["s1"].state == SliceState.CUT
    assert cut_plan.slices["s2"].state == SliceState.DONE


@pytest.mark.parametrize("issue_type", ["bug", "change", "feature"])
def test_contract_issues_lifecycle_and_repo_plan_isolation(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
    issue_type: str,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    bundle_before = GitSorAdapter(temp_git_repo).load()
    revision_before = bundle_before.manifest.revision
    plan_snapshot_before = bundle_before.plan.model_dump()

    create_result = handle_issue_create(
        context,
        type=issue_type,
        title=f"{issue_type} title",
        description="details",
        actor="agent",
        session_id="sess-1",
    )
    assert create_result["ok"] is True
    assert create_result["issue"]["status"] == "requested"
    issue_id = create_result["issue"]["id"]

    agent_accept = handle_issue_accept(context, actor="agent", issue_id=issue_id)
    assert agent_accept["ok"] is False
    assert agent_accept["code"] == RejectionCode.ILLEGAL_ACTOR.value

    accept_result = handle_issue_accept(context, actor="human", issue_id=issue_id)
    assert accept_result["ok"] is True
    assert accept_result["issue"]["status"] == "accepted"

    complete_result = handle_issue_complete(context, actor="human", issue_id=issue_id)
    assert complete_result["ok"] is True
    assert complete_result["issue"]["status"] == "completed"

    db_session.expire_all()
    IssuesAuditor(db_session).assert_clean()

    bundle_after = GitSorAdapter(temp_git_repo).load()
    assert bundle_after.manifest.revision == revision_before
    assert bundle_after.plan.model_dump() == plan_snapshot_before

    invalid_type = handle_issue_create(
        context,
        type="hotfix",
        title="bad",
        actor="agent",
    )
    assert invalid_type["ok"] is False
    assert invalid_type["code"] == "invalid_issue_type"

    with patch.object(
        IssuesService,
        "create",
        side_effect=OperationalError("statement", {}, Exception("db unavailable")),
    ):
        unavailable = handle_issue_create(
            context,
            type="bug",
            title="broken db",
            actor="agent",
        )
        assert unavailable["ok"] is False
        assert unavailable["code"] == "issues_unavailable"

    orient_result = handle_orient(context)
    assert orient_result["ok"] is True
    assert orient_result["work_order"] is not None


@pytest.mark.no_plan_audit
def test_contract_plan_auditor_catches_broken_post_condition(temp_git_repo: Path,
    workspace_store: WorkspaceStore) -> None:
    """Negative proof: end-state audit fixture path rejects corrupted SOR."""
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)

    bundle = GitSorAdapter(temp_git_repo).load()
    bundle.manifest.revision = -1
    write_tree_legacy(temp_git_repo, bundle)
    rehydrate_store(temp_git_repo, workspace_store)

    with pytest.raises(AssertionError, match="revision_non_negative"):
        PlanAuditor(temp_git_repo).assert_clean()
