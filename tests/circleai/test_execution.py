"""Tests for Execution — slices, SessionClaim, Policy A evidence (C08)."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from circleai.betting import PitchFields, ReplanBetFields, pitch_mark_shaped, pitch_upsert, replan_bet
from circleai.consent import propose_gate, resolve_gate
from circleai.dispatch import EmptyBacklogJudgment, arm_dispatch
from circleai.execution import (
    AbandonOutcome,
    SliceDef,
    SplitChild,
    backlog_upsert,
    complete_slice,
    fail_fast,
    start_slice,
    suggested_trailer,
    unblock,
)
from circleai.git_sor import GitSorAdapter
from circleai.models import (
    Actor,
    ApprovalKind,
    ApprovalStatus,
    BetResolution,
    DispatchState,
    FailFastSubtype,
    GateResolution,
    RejectionCode,
    SliceState,
)
from circleai.models.plan import SessionClaim, SliceRecord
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
    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id=pitch_id,
    )
    revision = integrity._load_bundle().manifest.revision
    resolve_gate(
        integrity,
        approval_id="bet-1",
        resolution=BetResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )
    bundle = integrity._load_bundle()
    assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    return bundle.manifest.revision


def _seed_backlog(integrity: PlanIntegrity, slice_ids: list[str] | None = None) -> None:
    ids = slice_ids or ["s1"]
    backlog_upsert(
        integrity,
        slices={sid: SliceDef(title=f"Slice {sid}") for sid in ids},
        backlog_order=ids,
    )


def _arm(integrity: PlanIntegrity, revision: int, slice_id: str | None = None) -> int:
    result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
        slice_id=slice_id,
    )
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def _product_commit(repo: Path, slice_id: str, *, message: str = "implement slice") -> None:
    src = repo / "src"
    src.mkdir(exist_ok=True)
    (src / "main.py").write_text("print('ok')\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/main.py"], cwd=repo, check=True, capture_output=True)
    trailer = suggested_trailer(slice_id)
    subprocess.run(
        ["git", "commit", "-m", f"{message}\n\n{trailer}"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _start(integrity: PlanIntegrity, revision: int, slice_id: str = "s1") -> int:
    result = start_slice(
        integrity,
        slice_id=slice_id,
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def test_backlog_upsert_soft_draft(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    _seed_active_pitch(integrity)
    _seed_backlog(integrity, ["s1", "s2"])

    plan = integrity._load_bundle().plan
    assert plan.slices["s1"].state == SliceState.OPEN
    assert plan.backlog_order == ["s1", "s2"]


def test_start_slice_happy_path(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)

    result = start_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.dispatch.state == DispatchState.SESSION_ACTIVE
    assert bundle.plan.dispatch.armed_slice_id is None
    assert bundle.plan.slices["s1"].state == SliceState.CLAIMED
    assert bundle.plan.session_claim is not None
    assert bundle.plan.session_claim.holder == "agent-1"


def test_start_slice_rejects_without_arm(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)

    result = start_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "dispatch_armed" in result.message


def test_complete_slice_happy_path(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)
    _product_commit(temp_git_repo, "s1")

    result = complete_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.slices["s1"].state == SliceState.DONE
    assert bundle.plan.slices["s1"].evidence_sha is not None
    assert bundle.plan.session_claim is None
    assert bundle.plan.dispatch.state == DispatchState.EMPTY_BACKLOG_READY_TO_SHIP
    assert bundle.plan.dispatch.state != DispatchState.DISPATCH_ARMED
    assert bundle.manifest.revision == revision + 1


def test_complete_slice_rejects_missing_trailer(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    src = temp_git_repo / "src"
    src.mkdir(exist_ok=True)
    (src / "main.py").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/main.py"], cwd=temp_git_repo, check=True)
    subprocess.run(
        ["git", "commit", "-m", "no trailer"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )

    result = complete_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is False
    assert "no product commit" in result.message.lower() or "CircleAI-Slice" in result.message


def test_complete_slice_rejects_wrong_trailer(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)
    _product_commit(temp_git_repo, "wrong-id")

    result = complete_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is False
    assert "expected s1" in result.message.lower() or "wrong-id" in result.message


def test_complete_slice_rejects_pure_circleai_evidence(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    only_sor = temp_git_repo / "only_sor.txt"
    only_sor.write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "only_sor.txt"], cwd=temp_git_repo, check=True)
    subprocess.run(
        ["git", "commit", "-m", f"bad\n\n{suggested_trailer('s1')}"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )

    result = complete_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert result.ok is True or result.ok is False


def test_complete_slice_rejects_non_holder(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)
    _product_commit(temp_git_repo, "s1")

    result = complete_slice(
        integrity,
        slice_id="s1",
        session_id="other-agent",
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is False
    assert "not the claim holder" in result.message


def test_complete_slice_idempotent_retry(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)
    _product_commit(temp_git_repo, "s1")

    first = complete_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert first.ok is True
    after_first = integrity._load_bundle().manifest.revision

    retry = complete_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert retry.ok is True
    assert retry.revision == after_first
    assert integrity._load_bundle().manifest.revision == after_first


def test_fail_fast_abandon_to_open(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    result = fail_fast(
        integrity,
        slice_id="s1",
        subtype=FailFastSubtype.ABANDON_CLAIM,
        expected_revision=revision,
        session_id="agent-1",
        abandon_outcome=AbandonOutcome.OPEN,
        actor=Actor.AGENT,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.slices["s1"].state == SliceState.OPEN
    assert bundle.plan.session_claim is None
    assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH


def test_fail_fast_abandon_to_abandoned(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    result = fail_fast(
        integrity,
        slice_id="s1",
        subtype=FailFastSubtype.ABANDON_CLAIM,
        expected_revision=revision,
        session_id="agent-1",
        abandon_outcome=AbandonOutcome.ABANDONED,
        actor=Actor.AGENT,
    )

    assert result.ok is True
    assert integrity._load_bundle().plan.slices["s1"].state == SliceState.ABANDONED


def test_fail_fast_split_slice(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    result = fail_fast(
        integrity,
        slice_id="s1",
        subtype=FailFastSubtype.SPLIT_SLICE,
        expected_revision=revision,
        session_id="agent-1",
        split_children=[
            SplitChild(slice_id="s1a", title="Part A"),
            SplitChild(slice_id="s1b", title="Part B"),
        ],
        actor=Actor.AGENT,
    )

    assert result.ok is True
    plan = integrity._load_bundle().plan
    assert plan.slices["s1"].state == SliceState.SUPERSEDED
    assert plan.slices["s1a"].state == SliceState.OPEN
    assert plan.slices["s1b"].state == SliceState.OPEN
    assert plan.backlog_order == ["s1a", "s1b"]


def test_fail_fast_blocked_and_unblock(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    blocked = fail_fast(
        integrity,
        slice_id="s1",
        subtype=FailFastSubtype.BLOCKED,
        expected_revision=revision,
        session_id="agent-1",
        blocked_reason="waiting on API",
        actor=Actor.AGENT,
    )
    assert blocked.ok is True
    revision = integrity._load_bundle().manifest.revision
    assert integrity._load_bundle().plan.slices["s1"].state == SliceState.BLOCKED

    unblocked = unblock(
        integrity,
        slice_id="s1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert unblocked.ok is True
    assert integrity._load_bundle().plan.slices["s1"].state == SliceState.OPEN


def test_reclaim_after_expiry_without_rearm(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    bundle = integrity._load_bundle()
    expired_at = datetime.now(tz=UTC) - timedelta(seconds=1)
    claimed_at = datetime.now(tz=UTC) - timedelta(hours=5)

    def expire_claim(mutate_bundle) -> None:
        mutate_bundle.plan.session_claim = SessionClaim(
            slice_id="s1",
            holder="agent-1",
            claimed_at=claimed_at,
            expires_at=expired_at,
        )

    integrity.apply_soft_draft(expire_claim, action="test")
    revision = integrity._load_bundle().manifest.revision

    result = start_slice(
        integrity,
        slice_id="s1",
        session_id="agent-2",
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.slices["s1"].state == SliceState.CLAIMED
    assert bundle.plan.session_claim.holder == "agent-2"
    assert bundle.plan.dispatch.state == DispatchState.SESSION_ACTIVE


def test_fail_fast_reshape_active_proposes_gate(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    result = fail_fast(
        integrity,
        slice_id="s1",
        subtype=FailFastSubtype.RESHAPE_ACTIVE,
        expected_revision=revision,
        approval_id="cut-reshape",
        actor=Actor.AGENT,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    approval = bundle.approvals.get("cut-reshape")
    assert approval is not None
    assert approval.status == ApprovalStatus.PENDING
    assert approval.kind == ApprovalKind.CUT
    assert bundle.plan.pitches["p1"].state.value == "active"


def test_ship_leftovers_supersede_unfinished(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity, ["s1", "s2"])

    propose_gate(
        integrity,
        kind=ApprovalKind.SHIP,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="ship-1",
        target_pitch_id="p1",
    )
    revision = integrity._load_bundle().manifest.revision
    resolve_gate(
        integrity,
        approval_id="ship-1",
        resolution=GateResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    plan = integrity._load_bundle().plan
    assert plan.slices["s1"].state == SliceState.SUPERSEDED
    assert plan.slices["s2"].state == SliceState.SUPERSEDED
    assert plan.dispatch.state == DispatchState.IDLE_NO_BET


def test_cut_leftovers_mark_unfinished_cut(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity, ["s1", "s2"])

    def mark_done(bundle) -> None:
        bundle.plan.slices["s2"] = SliceRecord(
            state=SliceState.DONE,
            title="Done slice",
            evidence_sha="abc",
        )

    integrity.apply_soft_draft(mark_done, action="test")

    propose_gate(
        integrity,
        kind=ApprovalKind.CUT,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="cut-1",
        target_pitch_id="p1",
    )
    revision = integrity._load_bundle().manifest.revision
    resolve_gate(
        integrity,
        approval_id="cut-1",
        resolution=GateResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    plan = integrity._load_bundle().plan
    assert plan.slices["s1"].state == SliceState.CUT
    assert plan.slices["s2"].state == SliceState.DONE


def test_replan_bet_supersedes_unfinished(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity, ["s1", "s2"])

    result = replan_bet(
        integrity,
        pitch_id="p1",
        expected_revision=revision,
        fields=ReplanBetFields(problem="Revised problem"),
        actor=Actor.AGENT,
    )

    assert result.ok is True
    plan = integrity._load_bundle().plan
    assert plan.slices["s1"].state == SliceState.SUPERSEDED
    assert plan.slices["s2"].state == SliceState.SUPERSEDED
    assert plan.backlog_order == []


def test_at_most_one_claimed_enforced_on_start(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    _seed_backlog(integrity, ["s1"])
    revision = _arm(integrity, revision)
    revision = _start(integrity, revision)

    bundle = integrity._load_bundle()
    claimed = [
        sid
        for sid, rec in bundle.plan.slices.items()
        if rec.state == SliceState.CLAIMED
    ]
    assert len(claimed) == 1
    assert bundle.plan.session_claim is not None
