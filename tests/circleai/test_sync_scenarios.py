"""Mandatory sync pivot scenarios T1–T12 (S10)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session
from typer.testing import CliRunner

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.cli.main import app
from circleai.consent import propose_gate, resolve_gate
from circleai.dispatch import arm_dispatch
from circleai.execution import complete_slice, start_slice
from circleai.git_sor import GitSorAdapter
from circleai.git_sor.paths import adr_path
from circleai.models import (
    Actor,
    ApprovalDraft,
    ApprovalKind,
    DirtyReason,
    DirtyState,
    DispatchState,
    GateResolution,
    PitchState,
    RejectionCode,
    SliceState,
    WorkOrderAction,
)
from circleai.models.envelopes import SuccessEnvelope
from circleai.models.sync import ApplyMode
from circleai.orientation.service import orient
from circleai.plan_integrity import PlanIntegrity
from circleai.transition_api.handlers import handle_issue_create, handle_issue_list
from circleai.transition_api.context import TransitionContext
from circleai.workspace.apply import apply_envelope_file_bundle
from circleai.workspace.store import WorkspaceStore
from circleai.workspace.verify import VerifyStatus, verify_pending_apply

from contract_helpers import (
    assert_separate_product_and_sor_commits,
    full_pitch_fields,
    product_commit,
    propose_bet_gate,
    seed_active_pitch,
    seed_backlog,
    seed_shaped_pitch,
    seed_sor,
)

runner = CliRunner()


@pytest.fixture
def workspace_store(db_session: Session) -> WorkspaceStore:
    return WorkspaceStore(db_session)


@pytest.fixture(autouse=True)
def agent_apply_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")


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


def _seed_sor_legacy(repo: Path) -> PlanIntegrity:
    _commit_readme(repo)
    integrity = PlanIntegrity(GitSorAdapter(repo))
    result = integrity.run_durable_mutator(
        action="seed",
        expected_revision=0,
        mutate=lambda _bundle: None,
    )
    assert result.ok is True
    return integrity


def _seed_shaped_pitch_legacy(integrity: PlanIntegrity, pitch_id: str = "p1") -> int:
    pitch_upsert(
        integrity,
        pitch_id=pitch_id,
        queue_position=0,
        fields=full_pitch_fields(),
    )
    result = pitch_mark_shaped(integrity, pitch_id=pitch_id, expected_revision=1)
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def _integrity_with_store(
    repo: Path,
    workspace_store: WorkspaceStore,
) -> PlanIntegrity:
    return PlanIntegrity(GitSorAdapter(repo), workspace_store=workspace_store)


def _propose_bet_gate(
    repo: Path,
    workspace_store: WorkspaceStore,
) -> tuple[int, SuccessEnvelope]:
    legacy = _seed_sor_legacy(repo)
    revision = _seed_shaped_pitch_legacy(legacy)
    integrity = _integrity_with_store(repo, workspace_store)
    result = propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id="p1",
    )
    assert result.ok is True
    assert isinstance(result, SuccessEnvelope)
    return revision, result


def test_t1_soft_draft_apply_orient_clears_pending(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    _commit_readme(temp_git_repo)
    integrity = _integrity_with_store(temp_git_repo, workspace_store)
    result = pitch_upsert(
        integrity,
        pitch_id="p1",
        queue_position=0,
        fields=PitchFields(problem="Draft pitch"),
    )
    assert isinstance(result, SuccessEnvelope)
    assert result.apply_mode == ApplyMode.SOFT_DRAFT

    apply_envelope_file_bundle(temp_git_repo, result)
    assert verify_pending_apply(temp_git_repo, workspace_store).status == VerifyStatus.CLEARED

    envelope = orient(temp_git_repo, workspace_store=workspace_store)
    assert envelope.dirty == DirtyState.DRAFT_LOCAL
    assert envelope.work_order is not None
    warnings = envelope.work_order.warnings or []
    assert not any("pending_apply:" in warning for warning in warnings)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    assert workspace_store.get_pending_apply(workspace.id) is None


def test_t2_partial_durable_apply_blocks_mutators(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    revision, result = _propose_bet_gate(temp_git_repo, workspace_store)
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

    integrity = _integrity_with_store(temp_git_repo, workspace_store)
    blocked = propose_gate(
        integrity,
        kind=ApprovalKind.SHIP,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="ship-1",
        target_pitch_id="p1",
    )
    assert blocked.ok is False
    assert blocked.code == RejectionCode.GUARD_FAILED


def test_t3_durable_full_apply_commit_orient_clean(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    revision, result = _propose_bet_gate(temp_git_repo, workspace_store)
    assert result.commit_reminder is not None
    assert result.suggested_commit_message is not None

    apply_envelope_file_bundle(temp_git_repo, result)
    assert verify_pending_apply(temp_git_repo, workspace_store).status == VerifyStatus.CLEARED

    head_sha = _commit_circleai(temp_git_repo, result.suggested_commit_message)
    envelope = orient(temp_git_repo, workspace_store=workspace_store)

    assert envelope.dirty == DirtyState.CLEAN
    assert envelope.work_order is not None
    warnings = envelope.work_order.warnings or []
    assert not any("pending_apply:" in warning for warning in warnings)
    assert not any("uncommitted_sor:" in warning for warning in warnings)

    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    manifest_row = workspace_store.get_manifest(workspace.id)
    assert manifest_row is not None
    assert manifest_row.last_sor_sha == head_sha
    assert manifest_row.revision == revision + 1


def test_t4_byte_tamper_apply_failed_no_revision_advance(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    revision, result = _propose_bet_gate(temp_git_repo, workspace_store)
    apply_envelope_file_bundle(temp_git_repo, result)
    plan_path = temp_git_repo / ".circleai" / "plan.json"
    content = plan_path.read_text(encoding="utf-8")
    tampered = content.replace(
        '"Users cannot log in"',
        '"Users cannot log in."',
        1,
    )
    assert tampered != content
    plan_path.write_text(tampered, encoding="utf-8")

    outcome = verify_pending_apply(temp_git_repo, workspace_store)
    assert outcome.status == VerifyStatus.FAILED
    assert outcome.dirty_reason == DirtyReason.APPLY_FAILED

    envelope = orient(temp_git_repo, workspace_store=workspace_store)
    assert envelope.dirty_reason == DirtyReason.APPLY_FAILED
    assert envelope.revision == result.revision

    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    assert workspace_store.get_pending_apply(workspace.id) is not None
    plan_row = workspace_store.get_plan(workspace.id)
    assert plan_row is not None
    assert plan_row.dirty == DirtyState.CONFLICT.value


def test_t5_stale_revision_blocked_while_pending_apply(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    revision, result = _propose_bet_gate(temp_git_repo, workspace_store)
    integrity = _integrity_with_store(temp_git_repo, workspace_store)

    blocked = propose_gate(
        integrity,
        kind=ApprovalKind.SHIP,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="ship-1",
        target_pitch_id="p1",
    )
    assert blocked.ok is False
    assert blocked.code in {RejectionCode.GUARD_FAILED, RejectionCode.REVISION_MISMATCH}

    envelope = orient(temp_git_repo, workspace_store=workspace_store)
    assert envelope.work_order is not None
    warnings = envelope.work_order.warnings or []
    assert any("pending_apply:" in warning for warning in warnings)


def test_t6_pg_empty_repo_populated_orient_hydrates(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    db_session: Session,
) -> None:
    legacy = _seed_sor_legacy(temp_git_repo)
    revision = _seed_shaped_pitch_legacy(legacy)
    workspace_store.hydrate_from_repo(temp_git_repo)
    before = orient(temp_git_repo, workspace_store=workspace_store)

    db_session.execute(
        text(
            "TRUNCATE circleai.pending_apply, circleai.working_document, "
            "circleai.working_plan, circleai.working_manifest, "
            "circleai.repo_workspace CASCADE"
        )
    )
    db_session.commit()
    assert workspace_store.find_workspace(temp_git_repo) is None

    after = orient(temp_git_repo, workspace_store=workspace_store)
    assert after.revision == before.revision == revision

    loaded = workspace_store.load_working_bundle(temp_git_repo)
    assert loaded.manifest.revision == revision
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    manifest = workspace_store.get_manifest(workspace.id)
    assert manifest is not None
    assert manifest.revision == revision


def test_t7_pg_stale_repo_wins_rehydrate(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    legacy = _seed_sor_legacy(temp_git_repo)
    revision = _seed_shaped_pitch_legacy(legacy)
    workspace_store.hydrate_from_repo(temp_git_repo)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    workspace_store.upsert_manifest(
        workspace.id,
        revision=99,
        last_sor_sha="stale",
        content_hashes={"plan.json": "deadbeef"},
        indexes={"pitch_ids": []},
    )

    loaded = workspace_store.load_working_bundle(temp_git_repo)
    manifest = workspace_store.get_manifest(workspace.id)
    assert manifest is not None
    assert loaded.manifest.revision == revision
    assert manifest.revision == revision


def test_t8_adr_approve_bundle_atomicity(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    legacy = _seed_sor_legacy(temp_git_repo)
    revision = legacy._load_bundle().manifest.revision
    integrity = _integrity_with_store(temp_git_repo, workspace_store)

    proposed = propose_gate(
        integrity,
        kind=ApprovalKind.ADR_CREATE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="adr-1",
        draft=ApprovalDraft(
            title="Use Postgres",
            decision="Adopt Postgres for issues",
        ),
    )
    assert proposed.ok is True
    assert isinstance(proposed, SuccessEnvelope)
    apply_envelope_file_bundle(temp_git_repo, proposed)
    _commit_circleai(temp_git_repo, proposed.suggested_commit_message or "circleai: propose_gate [1]")
    verify_pending_apply(temp_git_repo, workspace_store)

    approved = resolve_gate(
        integrity,
        approval_id="adr-1",
        resolution=GateResolution.APPROVE,
        expected_revision=proposed.revision,
        actor=Actor.HUMAN,
    )
    assert approved.ok is True
    assert isinstance(approved, SuccessEnvelope)
    assert approved.file_bundle is not None
    paths = {entry.path for entry in approved.file_bundle}
    assert ".circleai/plan.json" in paths
    assert ".circleai/manifest.json" in paths
    assert any(path.startswith(".circleai/adrs/") for path in paths)
    assert any(path.startswith(".circleai/approvals/") for path in paths)

    first = approved.file_bundle[0]
    partial_path = temp_git_repo / first.path
    partial_path.parent.mkdir(parents=True, exist_ok=True)
    partial_path.write_text(first.content, encoding="utf-8")
    failed = verify_pending_apply(temp_git_repo, workspace_store)
    assert failed.status == VerifyStatus.FAILED
    assert not adr_path(temp_git_repo, "adr-1").exists()

    apply_envelope_file_bundle(temp_git_repo, approved)
    assert verify_pending_apply(temp_git_repo, workspace_store).status == VerifyStatus.CLEARED
    assert adr_path(temp_git_repo, "adr-1").exists()


def test_t9_issues_isolation_no_file_bundle(
    temp_git_repo: Path,
) -> None:
    context = seed_sor(temp_git_repo)
    listed = handle_issue_list(context)
    assert "file_bundle" not in listed

    created = handle_issue_create(
        context,
        type="bug",
        title="scenario isolation",
        actor="agent",
    )
    assert created["ok"] is True
    assert "file_bundle" not in created

    orient_result = orient(temp_git_repo)
    assert orient_result.ok is True


def test_t10_cli_human_mutators_apply_bundle(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CIRCLEAI_AGENT_APPLY", raising=False)
    ctx = seed_sor(temp_git_repo)
    revision = seed_shaped_pitch(ctx)
    revision = propose_bet_gate(ctx)

    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")

    resolve_result = runner.invoke(
        app,
        [
            "resolve-gate",
            "--repo",
            str(temp_git_repo),
            "--expected-revision",
            str(revision),
            "--approval-id",
            "bet-1",
            "--resolution",
            "approve",
            "--apply-bundle",
        ],
    )
    assert resolve_result.exit_code == 0
    assert "Applied" in resolve_result.stdout
    assert "commit_reminder" in resolve_result.stdout.lower() or "git add .circleai" in resolve_result.stdout

    reloaded = TransitionContext.from_repo(temp_git_repo).integrity._load_bundle()
    assert reloaded.plan.pitches["p1"].state == PitchState.ACTIVE
    _commit_circleai(
        temp_git_repo,
        f"circleai: resolve_gate [{reloaded.manifest.revision}]",
    )
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    workspace_store.clear_pending_apply(workspace.id)
    workspace_store.hydrate_from_repo(temp_git_repo)
    db_session.commit()

    monkeypatch.delenv("CIRCLEAI_AGENT_APPLY", raising=False)
    seed_backlog(TransitionContext.from_repo(temp_git_repo))
    revision = TransitionContext.from_repo(temp_git_repo).integrity._load_bundle().manifest.revision
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")

    arm_result = runner.invoke(
        app,
        [
            "arm-dispatch",
            "--repo",
            str(temp_git_repo),
            "--expected-revision",
            str(revision),
            "--apply-bundle",
        ],
    )
    assert arm_result.exit_code == 0, arm_result.stdout
    assert "Applied" in arm_result.stdout
    assert "pending_apply" in arm_result.stdout.lower() or "commit_reminder" in arm_result.stdout.lower()
    reloaded = TransitionContext.from_repo(temp_git_repo).integrity._load_bundle()
    assert reloaded.plan.dispatch.state == DispatchState.DISPATCH_ARMED


def test_t11_product_and_sor_commits_separate_under_agent_apply(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CIRCLEAI_AGENT_APPLY", raising=False)
    context = seed_sor(temp_git_repo)
    revision = seed_active_pitch(context)
    seed_backlog(context)
    revision = context.integrity._load_bundle().manifest.revision

    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    integrity = _integrity_with_store(temp_git_repo, workspace_store)

    arm_result = arm_dispatch(integrity, actor=Actor.HUMAN, expected_revision=revision)
    assert isinstance(arm_result, SuccessEnvelope)
    apply_envelope_file_bundle(temp_git_repo, arm_result)
    _commit_circleai(temp_git_repo, arm_result.suggested_commit_message or "circleai: arm_dispatch")
    revision = arm_result.revision

    started = start_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert isinstance(started, SuccessEnvelope)
    apply_envelope_file_bundle(temp_git_repo, started)
    _commit_circleai(temp_git_repo, started.suggested_commit_message or "circleai: start_slice")
    revision = started.revision

    no_product = complete_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert no_product.ok is False

    product_sha = product_commit(temp_git_repo, "s1")
    revision_before = revision
    completed = complete_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert isinstance(completed, SuccessEnvelope)
    assert completed.file_bundle is not None
    assert completed.pending_apply is True
    assert GitSorAdapter(temp_git_repo).load().plan.slices["s1"].state == SliceState.CLAIMED

    apply_envelope_file_bundle(temp_git_repo, completed)
    _commit_circleai(temp_git_repo, completed.suggested_commit_message or "circleai: complete_slice")
    assert GitSorAdapter(temp_git_repo).load().plan.slices["s1"].state == SliceState.DONE
    assert_separate_product_and_sor_commits(
        temp_git_repo,
        product_sha=product_sha,
        revision_before=revision_before,
        revision_after=completed.revision,
    )


def test_t12_mcp_crash_recovery_pending_apply_survives_restart(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    revision, result = _propose_bet_gate(temp_git_repo, workspace_store)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    pending_before = workspace_store.get_pending_apply(workspace.id)
    assert pending_before is not None

    restarted = _integrity_with_store(temp_git_repo, workspace_store)
    envelope = orient(temp_git_repo, workspace_store=workspace_store)
    assert envelope.work_order is not None
    warnings = envelope.work_order.warnings or []
    assert any("pending_apply:" in warning for warning in warnings)

    apply_envelope_file_bundle(temp_git_repo, result)
    outcome = verify_pending_apply(temp_git_repo, workspace_store)
    assert outcome.status == VerifyStatus.CLEARED
    assert workspace_store.get_pending_apply(workspace.id) is None

    after = orient(temp_git_repo, workspace_store=workspace_store)
    assert after.revision == revision + 1
    assert after.work_order is not None
    after_warnings = after.work_order.warnings or []
    assert not any("pending_apply:" in warning for warning in after_warnings)
    assert restarted._load_bundle().manifest.revision == revision + 1
