"""Render RepoPlanBundle into agent-apply file bundles (S04)."""

from __future__ import annotations

from pathlib import Path

from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.paths import (
    adr_path,
    approval_path,
    decision_filename,
    decision_path,
    manifest_path,
    pitch_path,
    plan_path,
    relative_circleai_path,
)
from circleai.models.manifest import ManifestIndexes
from circleai.models.serde import (
    dump_adr_document,
    dump_approval,
    dump_decision_entry,
    dump_manifest,
    dump_pitch_document,
    dump_plan,
)
from circleai.models.sync import ApplyMode, FileBundleEntry
from circleai.workspace.checksums import compute_bundle_hash, sha256_file_content

_SOFT_DRAFT_REMINDER = (
    "Save the returned .circleai/ files to the repo working tree. "
    "No SOR commit required yet."
)
_DURABLE_REMINDER_TEMPLATE = (
    'Save the returned .circleai/ files, then commit them: '
    'git add .circleai && git commit -m "{suggested_commit_message}"'
)


def _file_bundle_entry(path: Path, repo_root: Path, content: str) -> FileBundleEntry:
    return FileBundleEntry(
        path=path.relative_to(repo_root).as_posix(),
        content=content,
        sha256=sha256_file_content(content),
    )


def render_file_bundle(bundle: RepoPlanBundle, repo_root: Path) -> list[FileBundleEntry]:
    """Render a bundle to file entries mirroring ``GitSorAdapter.write_working_tree``."""
    entries: list[FileBundleEntry] = []
    hash_sources: list[tuple[Path, str]] = []

    plan_file = plan_path(repo_root)
    plan_content = dump_plan(bundle.plan)
    entries.append(_file_bundle_entry(plan_file, repo_root, plan_content))
    hash_sources.append((plan_file, plan_content))

    for pitch_id, doc in sorted(bundle.pitches.items()):
        path = pitch_path(repo_root, pitch_id)
        content = dump_pitch_document(doc)
        entries.append(_file_bundle_entry(path, repo_root, content))
        hash_sources.append((path, content))

    for approval_id, approval in sorted(bundle.approvals.items()):
        path = approval_path(repo_root, approval_id)
        content = dump_approval(approval)
        entries.append(_file_bundle_entry(path, repo_root, content))
        hash_sources.append((path, content))

    for adr_id, doc in sorted(bundle.adrs.items()):
        path = adr_path(repo_root, adr_id)
        content = dump_adr_document(doc)
        entries.append(_file_bundle_entry(path, repo_root, content))
        hash_sources.append((path, content))

    for entry_id, entry in sorted(bundle.decisions.items()):
        filename = decision_filename(entry_id, entry.at)
        path = decision_path(repo_root, filename)
        content = dump_decision_entry(entry)
        entries.append(_file_bundle_entry(path, repo_root, content))
        hash_sources.append((path, content))

    bundle.manifest.content_hashes = {
        relative_circleai_path(path, repo_root): sha256_file_content(content)
        for path, content in hash_sources
    }
    bundle.manifest.indexes = ManifestIndexes(
        pitch_ids=sorted(bundle.pitches.keys()),
        approval_ids=sorted(bundle.approvals.keys()),
        adr_ids=sorted(bundle.adrs.keys()),
        decision_ids=sorted(bundle.decisions.keys()),
    )

    manifest_file = manifest_path(repo_root)
    manifest_content = dump_manifest(bundle.manifest)
    entries.append(_file_bundle_entry(manifest_file, repo_root, manifest_content))

    return entries


def build_apply_envelope_fields(
    bundle: RepoPlanBundle,
    action: str,
    apply_mode: ApplyMode,
    *,
    repo_root: Path | None = None,
) -> dict:
    """Build envelope sync fields after rendering the file bundle."""
    root = repo_root if repo_root is not None else Path(".")
    file_bundle = render_file_bundle(bundle, root)
    suggested_commit_message = f"circleai: {action} [{bundle.manifest.revision}]"

    if apply_mode == ApplyMode.SOFT_DRAFT:
        commit_reminder = _SOFT_DRAFT_REMINDER
        suggested: str | None = None
    else:
        commit_reminder = _DURABLE_REMINDER_TEMPLATE.format(
            suggested_commit_message=suggested_commit_message
        )
        suggested = suggested_commit_message

    return {
        "file_bundle": file_bundle,
        "bundle_hash": compute_bundle_hash(file_bundle),
        "commit_reminder": commit_reminder,
        "suggested_commit_message": suggested,
    }
