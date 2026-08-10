"""Legacy MCP direct-write helpers (S11 — test-only and human fix_tree escape hatch)."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path

from circleai.git_sor.adapter import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.errors import SorCommitError
from circleai.git_sor.paths import (
    adr_path,
    approval_path,
    circleai_root,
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


def write_working_tree(adapter: GitSorAdapter, bundle: RepoPlanBundle) -> None:
    """Write bundle artifacts under ``.circleai/`` and refresh content hashes."""
    repo_root = adapter.root
    circleai = circleai_root(repo_root)
    circleai.mkdir(parents=True, exist_ok=True)
    for subdir in ("pitches", "approvals", "adrs", "decisions"):
        (circleai / subdir).mkdir(parents=True, exist_ok=True)

    written_paths: list[Path] = []

    plan_file = plan_path(repo_root)
    plan_file.write_text(dump_plan(bundle.plan), encoding="utf-8")
    written_paths.append(plan_file)

    for pitch_id, doc in sorted(bundle.pitches.items()):
        path = pitch_path(repo_root, pitch_id)
        path.write_text(dump_pitch_document(doc), encoding="utf-8")
        written_paths.append(path)

    for approval_id, approval in sorted(bundle.approvals.items()):
        path = approval_path(repo_root, approval_id)
        path.write_text(dump_approval(approval), encoding="utf-8")
        written_paths.append(path)

    for adr_id, doc in sorted(bundle.adrs.items()):
        path = adr_path(repo_root, adr_id)
        path.write_text(dump_adr_document(doc), encoding="utf-8")
        written_paths.append(path)

    for entry_id, entry in sorted(bundle.decisions.items()):
        filename = decision_filename(entry_id, entry.at)
        path = decision_path(repo_root, filename)
        path.write_text(dump_decision_entry(entry), encoding="utf-8")
        written_paths.append(path)

    content_hashes = {
        relative_circleai_path(path, repo_root): _sha256_file(path)
        for path in written_paths
    }

    bundle.manifest.content_hashes = content_hashes
    bundle.manifest.indexes = ManifestIndexes(
        pitch_ids=sorted(bundle.pitches.keys()),
        approval_ids=sorted(bundle.approvals.keys()),
        adr_ids=sorted(bundle.adrs.keys()),
        decision_ids=sorted(bundle.decisions.keys()),
    )

    manifest_file = manifest_path(repo_root)
    manifest_file.write_text(dump_manifest(bundle.manifest), encoding="utf-8")


def sor_commit(adapter: GitSorAdapter, *, action: str, revision: int) -> str:
    """Stage ``.circleai/`` changes and create one SOR commit. Returns HEAD SHA."""
    settings = adapter._settings  # noqa: SLF001 — legacy escape hatch shares adapter config
    message = f"circleai: {action} [{revision}]"
    env = os.environ.copy()
    env["GIT_COMMITTER_NAME"] = settings.git_committer_name
    env["GIT_COMMITTER_EMAIL"] = settings.git_committer_email
    env["GIT_AUTHOR_NAME"] = settings.git_committer_name
    env["GIT_AUTHOR_EMAIL"] = settings.git_committer_email

    add_result = _run_git(adapter, ["add", "--", ".circleai"], env=env)
    if add_result.returncode != 0:
        raise SorCommitError(
            "git add failed for .circleai/",
            stderr=add_result.stderr,
        )

    commit_result = _run_git(adapter, ["commit", "-m", message], env=env)
    if commit_result.returncode != 0:
        raise SorCommitError(
            "git commit failed for SOR transition",
            stderr=commit_result.stderr,
        )

    sha_result = _run_git(adapter, ["rev-parse", "HEAD"], env=env)
    if sha_result.returncode != 0:
        raise SorCommitError(
            "git rev-parse HEAD failed after SOR commit",
            stderr=sha_result.stderr,
        )
    return sha_result.stdout.strip()


def _run_git(
    adapter: GitSorAdapter,
    args: list[str],
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=adapter.root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()
