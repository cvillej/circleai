from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from circleai.issues.service import IssuesService
from circleai.workspace.store import WorkspaceStore


@pytest.fixture
def workspace_store(db_session: Session) -> WorkspaceStore:
    return WorkspaceStore(db_session)


def test_migration_creates_workspace_tables(db_session: Session) -> None:
    rows = db_session.execute(
        text(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'circleai'
              AND table_name IN (
                'repo_workspace',
                'working_manifest',
                'working_plan',
                'working_document',
                'pending_apply'
              )
            ORDER BY table_name
            """
        )
    ).all()

    assert [row[0] for row in rows] == [
        "pending_apply",
        "repo_workspace",
        "working_document",
        "working_manifest",
        "working_plan",
    ]


def test_get_or_create_workspace_normalizes_path(workspace_store: WorkspaceStore) -> None:
    workspace = workspace_store.get_or_create_workspace("/tmp/circleai-test-repo")
    again = workspace_store.get_or_create_workspace("/tmp/circleai-test-repo/")

    assert workspace.id == again.id
    assert workspace.repo_root.endswith("/circleai-test-repo")


def test_manifest_plan_documents_crud_round_trip(workspace_store: WorkspaceStore) -> None:
    workspace = workspace_store.get_or_create_workspace("/tmp/circleai-crud")
    synced = datetime(2026, 8, 10, 12, 0, tzinfo=UTC)

    manifest = workspace_store.upsert_manifest(
        workspace.id,
        revision=3,
        last_sor_sha="abc123",
        content_hashes={".circleai/plan.json": "deadbeef"},
        indexes={"pitch_ids": ["p1"]},
        synced_at=synced,
    )
    plan = workspace_store.upsert_plan(
        workspace.id,
        dirty="clean",
        dirty_reason=None,
        recovery=None,
        plan_document={"revision": 3, "dispatch": {"state": "await_dispatch"}},
        synced_at=synced,
    )
    docs = workspace_store.upsert_documents(
        workspace.id,
        [
            {
                "doc_kind": "pitch",
                "doc_id": "p1",
                "relative_path": "pitches/p1.md",
                "body": "# Pitch one",
                "content_sha256": "1111",
            },
            {
                "doc_kind": "adr",
                "doc_id": "adr-1",
                "relative_path": "adrs/adr-1.md",
                "body": "# ADR 1",
                "content_sha256": "2222",
            },
        ],
    )

    assert manifest.revision == 3
    assert manifest.content_hashes[".circleai/plan.json"] == "deadbeef"
    assert plan.plan_document["revision"] == 3
    assert len(docs) == 2

    updated_docs = workspace_store.upsert_documents(
        workspace.id,
        [
            {
                "doc_kind": "pitch",
                "doc_id": "p1",
                "relative_path": "pitches/p1.md",
                "body": "# Pitch one updated",
                "content_sha256": "3333",
            }
        ],
    )

    assert len(updated_docs) == 1
    assert updated_docs[0].body == "# Pitch one updated"
    assert updated_docs[0].content_sha256 == "3333"


def test_pending_apply_lifecycle(workspace_store: WorkspaceStore) -> None:
    workspace = workspace_store.get_or_create_workspace("/tmp/circleai-pending")
    files = [
        {
            "path": ".circleai/plan.json",
            "content": "{}",
            "sha256": "abc",
        }
    ]

    pending = workspace_store.set_pending_apply(
        workspace.id,
        bundle_hash="bundle-hash-1",
        apply_mode="soft_draft",
        action="pitch_upsert",
        expected_revision_after=1,
        suggested_commit_message=None,
        files=files,
    )
    fetched = workspace_store.get_pending_apply(workspace.id)

    assert fetched is not None
    assert fetched.id == pending.id
    assert fetched.bundle_hash == "bundle-hash-1"
    assert fetched.apply_mode == "soft_draft"
    assert fetched.files == files

    replaced = workspace_store.set_pending_apply(
        workspace.id,
        bundle_hash="bundle-hash-2",
        apply_mode="durable_transition",
        action="propose_gate",
        expected_revision_after=2,
        suggested_commit_message="circleai: propose_gate [2]",
        files=files,
    )
    assert replaced.id == pending.id
    assert replaced.bundle_hash == "bundle-hash-2"
    assert replaced.apply_mode == "durable_transition"

    workspace_store.clear_pending_apply(workspace.id)
    assert workspace_store.get_pending_apply(workspace.id) is None


def test_issues_tables_unaffected_by_workspace_migration(db_session: Session) -> None:
    """Issues CRUD still works after workspace schema migration."""
    service = IssuesService(db_session)
    issue = service.create(type_code="bug", title="Still works")

    assert issue.title == "Still works"
    assert len(service.list()) == 1

    issue_types = db_session.execute(
        text("SELECT code FROM circleai.issue_type ORDER BY code")
    ).all()
    assert [row[0] for row in issue_types] == ["bug", "change", "feature"]
