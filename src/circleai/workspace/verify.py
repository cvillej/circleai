"""Verify pending_apply against repo tree bytes (S05)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from circleai.logging.otel import start_span
from circleai.models.enums import DirtyReason, DirtyState
from circleai.models.sync import ApplyMode, FileBundleEntry
from circleai.workspace.checksums import VerifyMismatch, verify_bundle_against_tree
from circleai.workspace.hydrate import persist_bundle

if TYPE_CHECKING:
    from circleai.workspace.store import WorkspaceStore


class VerifyStatus(StrEnum):
    NOOP = "noop"
    CLEARED = "cleared"
    FAILED = "failed"


@dataclass(frozen=True)
class VerifyOutcome:
    """Outcome of verify-on-load for a pending file_bundle."""

    status: VerifyStatus
    mismatches: list[VerifyMismatch] = field(default_factory=list)
    dirty: DirtyState | None = None
    dirty_reason: DirtyReason | None = None
    recovery: dict | None = None


def _files_to_entries(files: list[dict]) -> list[FileBundleEntry]:
    return [
        FileBundleEntry(path=item["path"], content=item["content"], sha256=item["sha256"])
        for item in files
    ]


def _build_apply_failed_recovery(mismatches: list[VerifyMismatch]) -> dict:
    failed_paths = [mismatch.path for mismatch in mismatches]
    steps = [
        "Re-apply all files from the pending file_bundle exactly.",
        f"Fix or restore paths: {', '.join(failed_paths)}",
        "Call orient to reload after apply.",
    ]
    return {
        "steps": steps,
        "failed_paths": failed_paths,
        "mismatches": [
            {
                "path": mismatch.path,
                "reason": mismatch.reason,
                "expected_sha256": mismatch.expected_sha256,
                "actual_sha256": mismatch.actual_sha256,
            }
            for mismatch in mismatches
        ],
    }


def _dirty_after_apply(apply_mode: str) -> DirtyState:
    if apply_mode == ApplyMode.SOFT_DRAFT:
        return DirtyState.DRAFT_LOCAL
    return DirtyState.CLEAN


def verify_pending_apply(
    repo_root: Path,
    workspace_store: WorkspaceStore,
) -> VerifyOutcome:
    """Verify pending bundle bytes on disk; clear or mark apply_failed."""
    with start_span("circleai.git.verify"):
        workspace = workspace_store.find_workspace(repo_root)
        if workspace is None:
            return VerifyOutcome(status=VerifyStatus.NOOP)

        pending = workspace_store.get_pending_apply(workspace.id)
        if pending is None:
            return VerifyOutcome(status=VerifyStatus.NOOP)

        entries = _files_to_entries(pending.files)
        result = verify_bundle_against_tree(repo_root, entries)

        if not result.ok:
            recovery = _build_apply_failed_recovery(result.mismatches)
            plan_row = workspace_store.get_plan(workspace.id)
            plan_document = plan_row.plan_document if plan_row is not None else {}
            workspace_store.upsert_plan(
                workspace.id,
                dirty=DirtyState.CONFLICT.value,
                dirty_reason=DirtyReason.APPLY_FAILED.value,
                recovery=recovery,
                plan_document=plan_document,
            )
            return VerifyOutcome(
                status=VerifyStatus.FAILED,
                mismatches=result.mismatches,
                dirty=DirtyState.CONFLICT,
                dirty_reason=DirtyReason.APPLY_FAILED,
                recovery=recovery,
            )

        apply_mode = pending.apply_mode
        workspace_store.clear_pending_apply(workspace.id)
        bundle = workspace_store.hydrate_from_repo(repo_root)

        target_dirty = _dirty_after_apply(apply_mode)
        if bundle.plan.dirty != target_dirty:
            bundle.plan.dirty = target_dirty
            bundle.plan.dirty_reason = None
            bundle.plan.recovery = None
            persist_bundle(workspace_store, repo_root, bundle)

        manifest_row = workspace_store.get_manifest(workspace.id)
        if manifest_row is not None and manifest_row.revision != bundle.manifest.revision:
            workspace_store.rehydrate_from_repo(repo_root)

        return VerifyOutcome(status=VerifyStatus.CLEARED)
