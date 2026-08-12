"""Tests for Orientation WorkOrder projection (C10)."""
from __future__ import annotations
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path
import pytest
from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import propose_gate, resolve_gate
from circleai.dispatch import EmptyBacklogJudgment, after_complete_or_release, arm_dispatch
from circleai.execution import start_slice
from circleai.git_sor import GitSorAdapter
from circleai.models import Actor, ApprovalDraft, ApprovalKind, BetResolution, DirtyReason, DirtyState, DispatchState, PitchState, SliceState, WorkOrderAction
from circleai.models.plan import Pitch, SessionClaim, SliceRecord
from circleai.orientation import orient
from circleai.plan_integrity import PlanIntegrity
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import commit_readme, finish, full_pitch_fields, rehydrate_store, seed_active_pitch, seed_shaped_pitch, seed_sor, write_tree_legacy

def _seed_backlog(temp_git_repo: Path, workspace_store: WorkspaceStore, integrity: PlanIntegrity, slice_ids: list[str] | None=None) -> None:
    ids = slice_ids or ['s1']

    def mutate(bundle) -> None:
        for index, slice_id in enumerate(ids):
            bundle.plan.slices[slice_id] = SliceRecord(state=SliceState.OPEN, title=f'Slice {slice_id}', backlog_position=index)
            if slice_id not in bundle.plan.backlog_order:
                bundle.plan.backlog_order.append(slice_id)
    finish(temp_git_repo, workspace_store, integrity.apply_soft_draft(mutate, action='test'))

def _arm(temp_git_repo: Path, workspace_store: WorkspaceStore, integrity: PlanIntegrity, revision: int) -> int:
    result = finish(temp_git_repo, workspace_store, arm_dispatch(integrity, actor=Actor.HUMAN, expected_revision=revision))
    assert result.ok is True
    return integrity._load_bundle().manifest.revision

def _start(temp_git_repo: Path, workspace_store: WorkspaceStore, integrity: PlanIntegrity, revision: int) -> int:
    result = finish(temp_git_repo, workspace_store, start_slice(integrity, slice_id='s1', session_id='agent-1', expected_revision=revision, actor=Actor.AGENT))
    assert result.ok is True
    return integrity._load_bundle().manifest.revision

def _write_plan(temp_git_repo: Path, workspace_store: WorkspaceStore, integrity: PlanIntegrity, mutate) -> None:
    bundle = integrity._load_bundle()
    mutate(bundle)
    write_tree_legacy(temp_git_repo, bundle)
    rehydrate_store(temp_git_repo, workspace_store)

def _work_order(repo: Path, workspace_store: WorkspaceStore, **kwargs):
    result = orient(repo, workspace_store=workspace_store, **kwargs)
    assert result.ok is True
    assert result.work_order is not None
    return result.work_order

@pytest.mark.parametrize(('dirty', 'dirty_reason', 'expected_action'), [(DirtyState.CONFLICT, DirtyReason.STALE_REVISION, WorkOrderAction.ORIENT_RELOAD), (DirtyState.CONFLICT, DirtyReason.MERGE_CONFLICT, WorkOrderAction.FIX_TREE), (DirtyState.TRANSITION_PENDING, DirtyReason.TRANSITION_FAILED, WorkOrderAction.RETRY_TRANSITION)])
def test_orient_dirty_recovery_actions(temp_git_repo: Path, dirty: DirtyState, dirty_reason: DirtyReason, expected_action: WorkOrderAction, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)

    def mutate(bundle) -> None:
        bundle.plan.dirty = dirty
        bundle.plan.dirty_reason = dirty_reason
        bundle.plan.recovery = {'steps': ['retry the failed transition']}
    _write_plan(temp_git_repo, workspace_store, integrity, mutate)
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == expected_action
    assert work_order.recovery == ['retry the failed transition']

def test_orient_draft_local_falls_through_to_idle(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)

    def mutate(bundle) -> None:
        bundle.plan.dirty = DirtyState.DRAFT_LOCAL
        bundle.plan.pitch_queue = ['p1']
        bundle.plan.pitches['p1'] = Pitch(state=PitchState.SHIPPED, queue_position=0, problem='Done')
    finish(temp_git_repo, workspace_store, integrity.apply_soft_draft(mutate, action='test'))
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.IDLE
    assert work_order.dirty == DirtyState.DRAFT_LOCAL
    assert work_order.action not in {WorkOrderAction.ORIENT_RELOAD, WorkOrderAction.FIX_TREE, WorkOrderAction.RETRY_TRANSITION}

def test_orient_expired_claim_reclaim_or_abandon(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(temp_git_repo, workspace_store, integrity)
    _seed_backlog(temp_git_repo, workspace_store, integrity)
    revision = _arm(temp_git_repo, workspace_store, integrity, revision)
    _start(temp_git_repo, workspace_store, integrity, revision)
    expired_at = datetime.now(tz=UTC) - timedelta(seconds=1)
    claimed_at = datetime.now(tz=UTC) - timedelta(hours=5)

    def expire_claim(bundle) -> None:
        bundle.plan.session_claim = SessionClaim(slice_id='s1', holder='agent-1', claimed_at=claimed_at, expires_at=expired_at)
    finish(temp_git_repo, workspace_store, integrity.apply_soft_draft(expire_claim, action='test'))
    work_order = _work_order(temp_git_repo, workspace_store, now=datetime.now(tz=UTC))
    assert work_order.action == WorkOrderAction.RECLAIM_OR_ABANDON
    assert work_order.args['slice_id'] == 's1'
    assert work_order.args['holder'] == 'agent-1'

def test_orient_session_active_complete_slice(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(temp_git_repo, workspace_store, integrity)
    _seed_backlog(temp_git_repo, workspace_store, integrity)
    revision = _arm(temp_git_repo, workspace_store, integrity, revision)
    _start(temp_git_repo, workspace_store, integrity, revision)
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.COMPLETE_SLICE
    assert work_order.args['slice_id'] == 's1'
    assert work_order.args['session_id'] == 'agent-1'
    assert WorkOrderAction.FAIL_FAST.value in work_order.args['alternatives']

def test_orient_dispatch_armed_start_slice(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(temp_git_repo, workspace_store, integrity)
    _seed_backlog(temp_git_repo, workspace_store, integrity)
    _arm(temp_git_repo, workspace_store, integrity, revision)
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.START_SLICE
    assert work_order.args['slice_id'] == 's1'
    assert work_order.args.get('session_id')

def test_orient_blocking_approval_outranks_await_dispatch(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_shaped_pitch(temp_git_repo, workspace_store, integrity)
    result = finish(temp_git_repo, workspace_store, propose_gate(integrity, kind=ApprovalKind.BET, expected_revision=revision, actor=Actor.AGENT, approval_id='bet-1', target_pitch_id='p1'))
    assert result.ok is True
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.WAIT_FOR_APPROVAL
    assert work_order.args['approval_ids'] == ['bet-1']

def test_orient_await_dispatch(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(temp_git_repo, workspace_store, integrity)
    _seed_backlog(temp_git_repo, workspace_store, integrity, ['s1', 's2'])
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.AWAIT_DISPATCH
    assert work_order.args['candidate_slice_id'] == 's1'
    assert work_order.args['active_pitch_id'] == 'p1'

@pytest.mark.parametrize(('judgment', 'expected_action'), [(EmptyBacklogJudgment.FILL_GAP, WorkOrderAction.FILL_GAP), (EmptyBacklogJudgment.READY_TO_SHIP, WorkOrderAction.READY_TO_SHIP), (EmptyBacklogJudgment.NEEDS_REPLAN, WorkOrderAction.NEEDS_REPLAN)])
def test_orient_empty_backlog_actions(temp_git_repo: Path, judgment: EmptyBacklogJudgment, expected_action: WorkOrderAction, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(temp_git_repo, workspace_store, integrity)

    def mutate(bundle) -> None:
        after_complete_or_release(bundle.plan, empty_judgment=judgment)
    finish(temp_git_repo, workspace_store, integrity.apply_soft_draft(mutate, action='test'))
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == expected_action

def test_orient_head_eligible_propose_gate(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    seed_shaped_pitch(temp_git_repo, workspace_store, integrity)
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.PROPOSE_GATE
    assert work_order.args['kind'] == ApprovalKind.BET.value
    assert work_order.args['pitch_id'] == 'p1'

def test_orient_pending_adr_wait_for_approval(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = integrity._load_bundle().manifest.revision
    result = finish(temp_git_repo, workspace_store, propose_gate(integrity, kind=ApprovalKind.ADR_CREATE, expected_revision=revision, actor=Actor.AGENT, approval_id='adr-1', draft=ApprovalDraft(title='Use Postgres', decision='Use Postgres for issues')))
    assert result.ok is True
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.WAIT_FOR_APPROVAL
    assert work_order.args['approval_ids'] == ['adr-1']

def test_orient_no_pitches_pitch_upsert(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    seed_sor(temp_git_repo, workspace_store)
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.PITCH_UPSERT

def test_orient_queue_head_intent_pitch_mark_shaped(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)

    def mutate(bundle) -> None:
        bundle.plan.pitch_queue = ['p1']
        bundle.plan.pitches['p1'] = Pitch(state=PitchState.INTENT, queue_position=0, problem='Draft problem')
    finish(temp_git_repo, workspace_store, integrity.apply_soft_draft(mutate, action='test'))
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.PITCH_MARK_SHAPED
    assert work_order.args['pitch_id'] == 'p1'

def test_orient_idle_when_no_actionable_work(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)

    def mutate(bundle) -> None:
        bundle.plan.pitch_queue = ['p1']
        bundle.plan.pitches['p1'] = Pitch(state=PitchState.SHIPPED, queue_position=0, problem='Done')
    finish(temp_git_repo, workspace_store, integrity.apply_soft_draft(mutate, action='test'))
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action == WorkOrderAction.IDLE

def test_orient_does_not_mutate_state(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(temp_git_repo, workspace_store, integrity)
    _seed_backlog(temp_git_repo, workspace_store, integrity)
    _arm(temp_git_repo, workspace_store, integrity, revision)
    before = integrity._load_bundle()
    _work_order(temp_git_repo, workspace_store)
    after = integrity._load_bundle()
    assert before.manifest.revision == after.manifest.revision
    assert before.plan.model_dump() == after.plan.model_dump()

def test_orient_action_in_closed_set(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(temp_git_repo, workspace_store, integrity)
    _seed_backlog(temp_git_repo, workspace_store, integrity)
    revision = _arm(temp_git_repo, workspace_store, integrity, revision)
    _start(temp_git_repo, workspace_store, integrity, revision)
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.action in WorkOrderAction

def test_orient_includes_pack_and_accepted_adrs(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(temp_git_repo, workspace_store, integrity)
    _seed_backlog(temp_git_repo, workspace_store, integrity, ['s1'])
    work_order = _work_order(temp_git_repo, workspace_store)
    assert work_order.pack is not None
    assert work_order.pack['pitch_queue'] == ['p1']
    assert work_order.pack['backlog_order'] == ['s1']
    assert work_order.pack['active_pitch_id'] == 'p1'

def test_orient_accepts_git_sor_adapter(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    seed_sor(temp_git_repo, workspace_store)
    adapter = GitSorAdapter(repo_root=temp_git_repo)
    result = orient(adapter, workspace_store=workspace_store)
    assert result.ok is True
    assert result.work_order is not None
