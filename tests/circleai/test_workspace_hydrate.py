"""Tests for WorkspaceStore hydrate / rehydrate / load_working_bundle (S03)."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.git_sor import GitSorAdapter, RepoPlanBundle
from circleai.models import (
    Actor,
    Approval,
    ApprovalKind,
    ApprovalStatus,
    PitchDocument,
    PitchState,
    empty_repo_plan,
)
from circleai.models.enums import DirtyState
from circleai.models.plan import Pitch
from circleai.workspace.checksums import sha256_file_content
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import write_tree_legacy


@pytest.fixture
def workspace_store(db_session: Session) -> WorkspaceStore:
    return WorkspaceStore(db_session)


def _sample_bundle(*, revision: int = 0) -> RepoPlanBundle:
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


def _write_sample_tree(repo: Path, *, revision: int = 0) -> RepoPlanBundle:
    bundle = _sample_bundle(revision=revision)
    write_tree_legacy(repo, bundle)
    return bundle


def test_hydrate_from_repo_populates_pg_from_tree(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    """T6 slice: empty PG + populated tree → hydrate → PG rows match tree."""
    expected = _write_sample_tree(temp_git_repo, revision=2)
    adapter = GitSorAdapter(temp_git_repo)
    tree_bundle = adapter.load()

    hydrated = workspace_store.hydrate_from_repo(temp_git_repo)

    assert hydrated.manifest.revision == expected.manifest.revision == 2
    assert hydrated.plan.dirty == DirtyState.CLEAN
    assert set(hydrated.pitches) == {"p1"}
    assert set(hydrated.approvals) == {"ap1"}

    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    manifest = workspace_store.get_manifest(workspace.id)
    plan = workspace_store.get_plan(workspace.id)
    documents = workspace_store.list_documents(workspace.id)

    assert manifest is not None
    assert manifest.revision == 2
    assert manifest.content_hashes == tree_bundle.manifest.content_hashes
    assert plan is not None
    assert plan.dirty == DirtyState.CLEAN.value
    assert plan.plan_document["pitch_queue"] == ["p1"]

    by_path = {doc.relative_path: doc for doc in documents}
    assert set(by_path) == {"pitches/p1.md", "approvals/ap1.json"}
    assert by_path["pitches/p1.md"].body == (temp_git_repo / ".circleai/pitches/p1.md").read_text(
        encoding="utf-8"
    )
    assert by_path["pitches/p1.md"].content_sha256 == sha256_file_content(
        by_path["pitches/p1.md"].body
    )


def test_load_working_bundle_uses_fresh_pg_without_reloading_tree(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    _write_sample_tree(temp_git_repo, revision=1)
    workspace_store.hydrate_from_repo(temp_git_repo)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    manifest_before = workspace_store.get_manifest(workspace.id)
    assert manifest_before is not None

    loaded = workspace_store.load_working_bundle(temp_git_repo)

    manifest_after = workspace_store.get_manifest(workspace.id)
    assert manifest_after is not None
    assert manifest_after.revision == manifest_before.revision == 1
    assert loaded.manifest.revision == 1
    assert set(loaded.pitches) == {"p1"}


def test_rehydrate_overwrites_stale_pg_when_tree_revision_differs(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    _write_sample_tree(temp_git_repo, revision=3)
    workspace_store.hydrate_from_repo(temp_git_repo)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)

    workspace_store.upsert_manifest(
        workspace.id,
        revision=99,
        last_sor_sha="stale",
        content_hashes={"plan.json": "deadbeef"},
        indexes={"pitch_ids": []},
    )
    workspace_store.upsert_plan(
        workspace.id,
        dirty="conflict",
        dirty_reason=None,
        recovery=None,
        plan_document={"revision": 99, "pitch_queue": []},
    )

    reloaded = workspace_store.load_working_bundle(temp_git_repo)

    manifest = workspace_store.get_manifest(workspace.id)
    plan = workspace_store.get_plan(workspace.id)
    assert manifest is not None
    assert plan is not None
    assert reloaded.manifest.revision == 3
    assert manifest.revision == 3
    # S11d: tree SHA unset → PG last_sor_sha preserved while revision/plan come from tree
    assert manifest.last_sor_sha == "stale"
    assert plan.dirty == DirtyState.CLEAN.value
    assert plan.plan_document["pitch_queue"] == ["p1"]


def test_rehydrate_clears_pending_apply(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    _write_sample_tree(temp_git_repo)
    workspace_store.hydrate_from_repo(temp_git_repo)
    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    workspace_store.set_pending_apply(
        workspace.id,
        bundle_hash="abc123",
        apply_mode="durable_transition",
        action="propose_gate",
        expected_revision_after=1,
        suggested_commit_message="circleai: propose_gate [1]",
        files=[{"path": ".circleai/plan.json", "content": "{}", "sha256": "00"}],
    )
    assert workspace_store.get_pending_apply(workspace.id) is not None

    workspace_store.rehydrate_from_repo(temp_git_repo)

    assert workspace_store.get_pending_apply(workspace.id) is None


def test_hydrate_empty_tree_persists_empty_bundle(
    workspace_store: WorkspaceStore,
    temp_git_repo: Path,
) -> None:
    hydrated = workspace_store.hydrate_from_repo(temp_git_repo)

    assert hydrated.manifest.revision == 0
    assert hydrated.plan.dirty == DirtyState.CLEAN
    assert hydrated.pitches == {}
    assert hydrated.approvals == {}

    workspace = workspace_store.get_or_create_workspace(temp_git_repo)
    assert workspace_store.get_manifest(workspace.id) is not None
    assert workspace_store.get_plan(workspace.id) is not None
    assert workspace_store.list_documents(workspace.id) == []

    loaded = workspace_store.load_working_bundle(temp_git_repo)
    assert loaded.manifest.revision == 0
    assert loaded.pitches == {}
