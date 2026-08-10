"""Tests for Consent Approval propose/resolve machine (C06)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import (
    blocking_approval_ids,
    has_blocking_approval,
    propose_gate,
    resolve_gate,
)
from circleai.git_sor import GitSorAdapter
from circleai.git_sor.paths import approval_path
from circleai.models import (
    Actor,
    ApprovalDraft,
    ApprovalKind,
    ApprovalStatus,
    BetResolution,
    DirtyState,
    GateResolution,
    PitchState,
    RejectionCode,
)
from circleai.models.enums import DecisionEventType, DispatchState
from circleai.models.plan import BetMetadata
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


def _seed_active_pitch(integrity: PlanIntegrity, pitch_id: str = "p1") -> tuple[int, str]:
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
    return integrity._load_bundle().manifest.revision, "bet-1"


def test_propose_bet_creates_pending_approval_and_decision_log(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)

    result = propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
    )

    assert result.ok is True
    assert result.revision == revision + 1
    assert result.dirty == DirtyState.CLEAN

    bundle = integrity._load_bundle()
    approval = bundle.approvals["bet-1"]
    assert approval.kind == ApprovalKind.BET
    assert approval.status == ApprovalStatus.PENDING
    assert approval.target_pitch_id == "p1"
    assert approval_path(temp_git_repo, "bet-1").is_file()
    assert any(
        entry.event_type == DecisionEventType.PROPOSE_GATE.value
        for entry in bundle.decisions.values()
    )


def test_resolve_bet_approve_activates_pitch_and_await_dispatch(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)

    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
    )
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
    pitch = bundle.plan.pitches["p1"]
    assert pitch.state == PitchState.ACTIVE
    assert pitch.bet is not None
    assert pitch.bet.approved_at is not None
    assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    assert bundle.approvals["bet-1"].status == ApprovalStatus.APPROVED
    assert bundle.approvals["bet-1"].outcome == BetResolution.APPROVE
    assert any(
        entry.event_type == DecisionEventType.RESOLVE_GATE.value
        for entry in bundle.decisions.values()
    )


def test_resolve_bet_pass_keeps_shaped(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)
    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="bet-1",
        resolution=BetResolution.PASS,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.pitches["p1"].state == PitchState.SHAPED
    assert bundle.plan.dispatch.state == DispatchState.IDLE_NO_BET
    assert bundle.approvals["bet-1"].outcome == BetResolution.PASS


def test_resolve_bet_reshape_returns_to_intent(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)
    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="bet-1",
        resolution=BetResolution.RESHAPE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.pitches["p1"].state == PitchState.INTENT
    assert bundle.approvals["bet-1"].outcome == BetResolution.RESHAPE


def test_agent_resolve_gate_rejected(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)
    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="bet-1",
        resolution=BetResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is False
    assert result.code == RejectionCode.ILLEGAL_ACTOR


def test_bet_reject_resolution_rejected(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)
    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="bet-1",
        resolution=GateResolution.REJECT,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "no reject" in result.message


def test_ship_approve_closes_bet_and_idle_no_bet(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision, _ = _seed_active_pitch(integrity)

    result = propose_gate(
        integrity,
        kind=ApprovalKind.SHIP,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="ship-1",
    )
    assert result.ok is True
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="ship-1",
        resolution=GateResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    pitch = bundle.plan.pitches["p1"]
    assert pitch.state == PitchState.SHIPPED
    assert pitch.bet is not None
    assert pitch.bet.closed_at is not None
    assert bundle.plan.dispatch.state == DispatchState.IDLE_NO_BET


def test_ship_reject_leaves_active(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision, _ = _seed_active_pitch(integrity)

    propose_gate(
        integrity,
        kind=ApprovalKind.SHIP,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="ship-1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="ship-1",
        resolution=GateResolution.REJECT,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.pitches["p1"].state == PitchState.ACTIVE
    assert bundle.approvals["ship-1"].status == ApprovalStatus.REJECTED


def test_cut_approve_closes_bet(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision, _ = _seed_active_pitch(integrity)

    propose_gate(
        integrity,
        kind=ApprovalKind.CUT,
        expected_revision=revision,
        actor=Actor.HUMAN,
        approval_id="cut-1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="cut-1",
        resolution=GateResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.pitches["p1"].state == PitchState.CUT
    assert bundle.plan.dispatch.state == DispatchState.IDLE_NO_BET


def test_adr_propose_stores_draft_no_adr_file(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = integrity._load_bundle().manifest.revision

    draft = ApprovalDraft(
        title="Use Postgres for issues",
        context="Need supporting store",
        decision="Adopt Postgres",
        consequences="Ops overhead",
    )
    result = propose_gate(
        integrity,
        kind=ApprovalKind.ADR_CREATE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="adr-1",
        draft=draft,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    approval = bundle.approvals["adr-1"]
    assert approval.draft is not None
    assert approval.draft.title == "Use Postgres for issues"
    assert not bundle.adrs


def test_adr_approve_writes_adr_reject_leaves_none(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = integrity._load_bundle().manifest.revision

    propose_gate(
        integrity,
        kind=ApprovalKind.ADR_CREATE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="adr-1",
        draft=ApprovalDraft(title="ADR title"),
    )
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="adr-1",
        resolution=GateResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )
    assert result.ok is True
    bundle = integrity._load_bundle()
    assert "adr-1" in bundle.adrs
    assert bundle.adrs["adr-1"].title == "ADR title"
    assert "adr-1" in bundle.plan.adrs_index

    revision = bundle.manifest.revision
    propose_gate(
        integrity,
        kind=ApprovalKind.ADR_CREATE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="adr-2",
        draft=ApprovalDraft(title="Another ADR"),
    )
    revision = integrity._load_bundle().manifest.revision

    result = resolve_gate(
        integrity,
        approval_id="adr-2",
        resolution=GateResolution.REJECT,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )
    assert result.ok is True
    assert "adr-2" not in integrity._load_bundle().adrs
    assert len(integrity._load_bundle().adrs) == 1
    assert integrity._load_bundle().approvals["adr-2"].status == ApprovalStatus.REJECTED


def test_blocking_helpers(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)

    bundle = integrity._load_bundle()
    assert has_blocking_approval(bundle) is False
    assert blocking_approval_ids(bundle) == []

    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
    )
    bundle = integrity._load_bundle()
    assert has_blocking_approval(bundle) is True
    assert blocking_approval_ids(bundle) == ["bet-1"]

    revision = bundle.manifest.revision
    propose_gate(
        integrity,
        kind=ApprovalKind.ADR_CREATE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="adr-1",
        draft=ApprovalDraft(title="Non-blocking ADR"),
    )
    bundle = integrity._load_bundle()
    assert has_blocking_approval(bundle) is True
    assert blocking_approval_ids(bundle) == ["bet-1"]


def test_propose_bet_without_shaped_head_rejects(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = integrity._load_bundle().manifest.revision

    result = propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "head-eligible" in result.message


def test_propose_ship_without_active_rejects(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)

    result = propose_gate(
        integrity,
        kind=ApprovalKind.SHIP,
        expected_revision=revision,
        actor=Actor.AGENT,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "active pitch" in result.message


def test_duplicate_pending_bet_rejects(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_shaped_pitch(integrity)

    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
    )
    revision = integrity._load_bundle().manifest.revision

    result = propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-2",
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "pending bet" in result.message
