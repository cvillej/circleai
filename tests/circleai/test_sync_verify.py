"""Tests for pending_apply verify-on-load (S05)."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.git_sor import GitSorAdapter, RepoPlanBundle
from circleai.models import (
    Actor,
    Approval,
    ApprovalKind,
    ApprovalStatus,
    DirtyReason,
    DirtyState,
    PitchDocument,
    PitchState,
    RejectionCode,
    WorkOrderAction,
    empty_repo_plan,
)
from circleai.models.plan import Pitch
from circleai.models.sync import ApplyMode, FileBundleEntry
from circleai.plan_integrity import PlanIntegrity
from circleai.workspace.bundle import build_apply_envelope_fields, render_file_bundle
from circleai.workspace.store import WorkspaceStore
from circleai.workspace.verify import VerifyStatus, verify_pending_apply


@pytest.fixture
def workspace_store(db_session: Session) -> WorkspaceStore:
    return WorkspaceStore(db_session)


def _sample_bundle(*, revision: int = 1) -> RepoPlanBundle:
    manifest, plan = empty_repo_plan()
    manifest.revision = revision
    plan.pitch_queue = ["p1"]
    plan.pitches = {
        "p1": Pitch(
            state=PitchState.SHAPED,
            queue_position=0,
            problem="Slow builds",
            approach="Cache dependencies",
        )
    }
    plan.approvals_index = ["ap1"]
    return RepoPlanBundle(
        manifest=manifest,
        plan=plan,
        pitches={
            "p1": PitchDocument(
                id="p1",
                state=PitchState.SHAPED,
                queue_position=0,
                problem="Slow builds",
                approach="Cache dependencies",
            )
        },
        approvals={
            "ap1": Approval(
                id="ap1",
                kind=ApprovalKind.BET,
                status=ApprovalStatus.PENDING,
                target_pitch_id="p1",
                proposer_actor=Actor.AGENT,
            )
        },
    )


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


def _pending_files(entries: list[FileBundleEntry]) -> list[dict]:
    return [
        {"path": entry.path, "content": entry.content, "sha256": entry.sha256}
        for entry in entries
    ]


def _apply_entries(repo: Path, entries: list[FileBundleEntry]) -> None:
    for entry in entries:
        path = repo / entry.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry.content, encoding="utf-8")


def _seed_pending_apply(
    workspace_store: WorkspaceStore,
    repo: Path,
    bundle: RepoPlanBundle,
    *,
    apply_mode: ApplyMode = ApplyMode.DURABLE_TRANSITION,
) -> list[FileBundleEntry]:
    workspace = workspace_store.get_or_create_workspace(repo)
    fields = build_apply_envelope_fields(
        bundle,
        "propose_gate",
        apply_mode,
        repo_root=repo,
    )
    entries: list[FileBundleEntry] = fields["file_bundle"]
    workspace_store.set_pending_apply(
        workspace.id,
        bundle_hash=fields["bundle_hash"],
        apply_mode=apply_mode.value,
        action="propose_gate",
        expected_revision_after=bundle.manifest.revision,
        suggested_commit_message=fields["suggested_commit_message"],
        files=_pending_files(entries),
    )
    return entries


def test_verify_pending_apply_noop_without_workspace(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    outcome = verify_pending_apply(temp_git_repo, workspace_store)
    assert outcome.status == VerifyStatus.NOOP


def test_verify_pending_apply_clears_on_full_apply(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    bundle = _sample_bundle(revision=2)
    entries = _seed_pending_apply(workspace_store, temp_git_repo, bundle)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)

    _apply_entries(temp_git_repo, entries)
    outcome = verify_pending_apply(temp_git_repo, workspace_store)

    assert outcome.status == VerifyStatus.CLEARED
    assert workspace_store.get_pending_apply(workspace.id) is None

    after = workspace_store.get_plan(workspace.id)
    assert after is not None
    assert after.dirty == DirtyState.CLEAN.value
    manifest = workspace_store.get_manifest(workspace.id)
    assert manifest is not None
    assert manifest.revision == 2


def test_verify_pending_apply_soft_draft_sets_draft_local(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    bundle = _sample_bundle(revision=1)
    entries = _seed_pending_apply(
        workspace_store,
        temp_git_repo,
        bundle,
        apply_mode=ApplyMode.SOFT_DRAFT,
    )
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    _apply_entries(temp_git_repo, entries)

    outcome = verify_pending_apply(temp_git_repo, workspace_store)

    assert outcome.status == VerifyStatus.CLEARED
    plan = workspace_store.get_plan(workspace.id)
    assert plan is not None
    assert plan.dirty == DirtyState.DRAFT_LOCAL.value


def test_verify_pending_apply_fails_on_partial_apply_t2(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    bundle = _sample_bundle(revision=3)
    entries = _seed_pending_apply(workspace_store, temp_git_repo, bundle)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)

    _apply_entries(temp_git_repo, [entries[0]])

    outcome = verify_pending_apply(temp_git_repo, workspace_store)

    assert outcome.status == VerifyStatus.FAILED
    assert outcome.dirty == DirtyState.CONFLICT
    assert outcome.dirty_reason == DirtyReason.APPLY_FAILED
    assert outcome.recovery is not None
    assert outcome.recovery["failed_paths"]
    assert workspace_store.get_pending_apply(workspace.id) is not None

    plan = workspace_store.get_plan(workspace.id)
    assert plan is not None
    assert plan.dirty == DirtyState.CONFLICT.value
    assert plan.dirty_reason == DirtyReason.APPLY_FAILED.value


def test_verify_pending_apply_fails_on_byte_tamper_t4(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    bundle = _sample_bundle(revision=4)
    entries = _seed_pending_apply(workspace_store, temp_git_repo, bundle)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)

    _apply_entries(temp_git_repo, entries)
    first = entries[0]
    tampered_path = temp_git_repo / first.path
    tampered_path.write_text(first.content + " ", encoding="utf-8")

    outcome = verify_pending_apply(temp_git_repo, workspace_store)

    assert outcome.status == VerifyStatus.FAILED
    assert len(outcome.mismatches) == 1
    assert outcome.mismatches[0].reason == "content_mismatch"
    assert workspace_store.get_pending_apply(workspace.id) is not None


def test_plan_integrity_flag_off_unchanged_without_store(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    integrity = PlanIntegrity(GitSorAdapter(temp_git_repo))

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


def test_plan_integrity_flag_off_ignores_pending_without_env(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("CIRCLEAI_AGENT_APPLY", raising=False)
    _commit_readme(temp_git_repo)
    bundle = _sample_bundle(revision=0)
    _seed_pending_apply(workspace_store, temp_git_repo, bundle)

    integrity = PlanIntegrity(
        GitSorAdapter(temp_git_repo),
        workspace_store=workspace_store,
    )
    result = integrity.apply_soft_draft(
        lambda bundle: bundle.plan.pitches.update(
            {
                "p2": Pitch(
                    state=PitchState.INTENT,
                    queue_position=1,
                    problem="Another pitch",
                )
            }
        ),
        action="test",
    )

    assert result.ok is True
    assert workspace_store.get_pending_apply(
        workspace_store.get_or_create_workspace(temp_git_repo).id
    ) is not None


def test_plan_integrity_hook_blocks_mutator_on_failed_verify(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    _commit_readme(temp_git_repo)
    bundle = _sample_bundle(revision=1)
    entries = _seed_pending_apply(workspace_store, temp_git_repo, bundle)
    _apply_entries(temp_git_repo, [entries[0]])

    integrity = PlanIntegrity(
        GitSorAdapter(temp_git_repo),
        workspace_store=workspace_store,
    )
    result = integrity.apply_soft_draft(
        lambda bundle: bundle.plan.pitches.update(
            {
                "p2": Pitch(
                    state=PitchState.INTENT,
                    queue_position=1,
                    problem="Blocked by verify",
                )
            }
        ),
        action="test",
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert result.dirty == DirtyState.CONFLICT
    assert result.dirty_reason == DirtyReason.APPLY_FAILED
    assert result.work_order is not None
    assert result.work_order.action == WorkOrderAction.ORIENT_RELOAD

    plan_file = temp_git_repo / ".circleai" / "plan.json"
    if plan_file.is_file():
        from circleai.models.serde import load_plan

        plan = load_plan(plan_file.read_text(encoding="utf-8"))
        assert "p2" not in plan.pitches


def test_render_file_bundle_used_for_pending_fixture(temp_git_repo: Path) -> None:
    bundle = _sample_bundle(revision=7)
    entries = render_file_bundle(bundle, temp_git_repo)
    assert entries
    assert all(entry.path.startswith(".circleai/") for entry in entries)
