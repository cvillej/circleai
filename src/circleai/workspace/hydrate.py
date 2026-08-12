"""Git tree ↔ Postgres working-store mapping for S03 hydrate/rehydrate."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from circleai.git_sor.bundle import RepoPlanBundle
from circleai.logging.configure import get_logger
from circleai.git_sor.paths import decision_filename
from circleai.models.adr_doc import AdrDocument
from circleai.models.approval import Approval
from circleai.models.decision import DecisionEntry
from circleai.models.manifest import Manifest, ManifestIndexes
from circleai.models.pitch_doc import PitchDocument
from circleai.models.plan import Plan
from circleai.models.serde import (
    dump_adr_document,
    dump_approval,
    dump_decision_entry,
    dump_pitch_document,
    load_adr_document,
    load_approval,
    load_decision_entry,
    load_pitch_document,
)
from circleai.workspace.checksums import sha256_file_content

if TYPE_CHECKING:
    from circleai.workspace.store import WorkspaceStore

logger = get_logger("circleai.workspace.hydrate")


class WorkspaceIncompleteError(Exception):
    """Raised when PG workspace rows are missing for bundle reconstruction."""


def bundle_to_document_rows(bundle: RepoPlanBundle) -> list[dict]:
    """Map narrative artifacts in a bundle to working_document upsert dicts."""
    documents: list[dict] = []

    for pitch_id, doc in sorted(bundle.pitches.items()):
        body = dump_pitch_document(doc)
        documents.append(
            {
                "doc_kind": "pitch",
                "doc_id": pitch_id,
                "relative_path": f"pitches/{pitch_id}.md",
                "body": body,
                "content_sha256": sha256_file_content(body),
            }
        )

    for approval_id, approval in sorted(bundle.approvals.items()):
        body = dump_approval(approval)
        documents.append(
            {
                "doc_kind": "approval",
                "doc_id": approval_id,
                "relative_path": f"approvals/{approval_id}.json",
                "body": body,
                "content_sha256": sha256_file_content(body),
            }
        )

    for adr_id, doc in sorted(bundle.adrs.items()):
        body = dump_adr_document(doc)
        documents.append(
            {
                "doc_kind": "adr",
                "doc_id": adr_id,
                "relative_path": f"adrs/{adr_id}.md",
                "body": body,
                "content_sha256": sha256_file_content(body),
            }
        )

    for entry_id, entry in sorted(bundle.decisions.items()):
        filename = decision_filename(entry_id, entry.at)
        body = dump_decision_entry(entry)
        documents.append(
            {
                "doc_kind": "decision",
                "doc_id": entry_id,
                "relative_path": f"decisions/{filename}",
                "body": body,
                "content_sha256": sha256_file_content(body),
            }
        )

    return documents


def persist_bundle(
    store: WorkspaceStore,
    repo_root: str | Path,
    bundle: RepoPlanBundle,
) -> UUID:
    """Upsert manifest, plan, and documents from a RepoPlanBundle."""
    workspace = store.get_or_create_workspace(repo_root)
    last_sor_sha = bundle.manifest.last_sor_sha
    if last_sor_sha is None:
        manifest_row = store.get_manifest(workspace.id)
        if manifest_row is not None and manifest_row.last_sor_sha is not None:
            last_sor_sha = manifest_row.last_sor_sha
            bundle.manifest.last_sor_sha = last_sor_sha
    store.upsert_manifest(
        workspace.id,
        revision=bundle.manifest.revision,
        last_sor_sha=last_sor_sha,
        content_hashes=dict(bundle.manifest.content_hashes),
        indexes=bundle.manifest.indexes.model_dump(mode="json"),
    )
    plan = bundle.plan
    store.upsert_plan(
        workspace.id,
        dirty=plan.dirty.value,
        dirty_reason=plan.dirty_reason.value if plan.dirty_reason else None,
        recovery=plan.recovery,
        plan_document=plan.model_dump(mode="json"),
    )
    store.upsert_documents(workspace.id, bundle_to_document_rows(bundle))
    return workspace.id


def bundle_from_workspace(store: WorkspaceStore, workspace_id: UUID) -> RepoPlanBundle:
    """Rebuild a RepoPlanBundle from PG working-store rows."""
    manifest_row = store.get_manifest(workspace_id)
    plan_row = store.get_plan(workspace_id)
    if manifest_row is None or plan_row is None:
        msg = f"workspace {workspace_id} missing manifest or plan rows"
        raise WorkspaceIncompleteError(msg)

    manifest = Manifest(
        revision=manifest_row.revision,
        last_sor_sha=manifest_row.last_sor_sha,
        content_hashes=dict(manifest_row.content_hashes),
        indexes=ManifestIndexes.model_validate(manifest_row.indexes),
    )
    plan = Plan.model_validate(plan_row.plan_document)

    pitches: dict[str, PitchDocument] = {}
    approvals: dict[str, Approval] = {}
    adrs: dict[str, AdrDocument] = {}
    decisions: dict[str, DecisionEntry] = {}

    for doc in store.list_documents(workspace_id):
        if doc.doc_kind == "pitch":
            pitches[doc.doc_id] = load_pitch_document(doc.body)
        elif doc.doc_kind == "approval":
            approvals[doc.doc_id] = load_approval(doc.body)
        elif doc.doc_kind == "adr":
            adrs[doc.doc_id] = load_adr_document(doc.body)
        elif doc.doc_kind == "decision":
            decisions[doc.doc_id] = load_decision_entry(doc.body)

    return RepoPlanBundle(
        manifest=manifest,
        plan=plan,
        pitches=pitches,
        approvals=approvals,
        adrs=adrs,
        decisions=decisions,
    )


def log_rehydrated_from_repo(repo_root: str, revision: int) -> None:
    logger.debug(
        "working_store_rehydrated_from_repo",
        repo_root=repo_root,
        revision=revision,
    )
