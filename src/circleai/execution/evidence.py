"""Policy A product commit evidence verification (C08)."""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from circleai.execution.errors import EvidenceError

TRAILER_PREFIX = "CircleAI-Slice:"
_TRAILER_PATTERN = re.compile(rf"^{re.escape(TRAILER_PREFIX)}\s*(\S+)\s*$", re.MULTILINE)


@dataclass(frozen=True)
class EvidenceResult:
    """Verified product commit evidence for slice completion."""

    commit_sha: str
    evidence_sha: str


def suggested_trailer(slice_id: str) -> str:
    """Return the suggested CircleAI-Slice trailer line."""
    return f"{TRAILER_PREFIX} {slice_id}"


def verify_slice_evidence(
    repo_root: Path,
    *,
    slice_id: str,
    claimed_at: datetime,
    head_sha: str | None = None,
) -> EvidenceResult:
    """Find a valid product commit with matching trailer after ``claimed_at``.

    Raises ``EvidenceError`` when evidence is missing, wrong, or pure SOR-only.
    """
    start = head_sha or _git_rev_parse(repo_root, "HEAD")
    claimed_epoch = int(claimed_at.astimezone(UTC).timestamp())

    for commit_sha in _walk_commits(repo_root, start):
        commit_time = _commit_epoch(repo_root, commit_sha)
        if commit_time < claimed_epoch:
            break

        changed_files = _changed_files(repo_root, commit_sha)
        if changed_files and all(path.startswith(".circleai/") for path in changed_files):
            continue

        body = _commit_body(repo_root, commit_sha)
        trailer_id = _extract_trailer_id(body)
        if trailer_id is None:
            continue
        if trailer_id != slice_id:
            msg = (
                f"commit {commit_sha[:8]} has CircleAI-Slice trailer for "
                f"{trailer_id}, expected {slice_id}"
            )
            raise EvidenceError(msg)

        if not changed_files:
            msg = f"commit {commit_sha[:8]} has trailer but no changed files"
            raise EvidenceError(msg)
        if all(path.startswith(".circleai/") for path in changed_files):
            msg = "pure .circleai/ commit cannot serve as slice completion evidence"
            raise EvidenceError(msg)

        return EvidenceResult(commit_sha=commit_sha, evidence_sha=commit_sha)

    msg = f"no product commit with CircleAI-Slice: {slice_id} after claim"
    raise EvidenceError(msg)


def _extract_trailer_id(body: str) -> str | None:
    match = _TRAILER_PATTERN.search(body)
    if match is None:
        return None
    return match.group(1)


def _walk_commits(repo_root: Path, start_sha: str) -> list[str]:
    result = subprocess.run(
        ["git", "rev-list", start_sha],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = f"git rev-list failed: {result.stderr.strip()}"
        raise EvidenceError(msg)
    return [line for line in result.stdout.splitlines() if line.strip()]


def _commit_epoch(repo_root: Path, commit_sha: str) -> int:
    result = subprocess.run(
        ["git", "show", "-s", "--format=%ct", commit_sha],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = f"git show failed for {commit_sha}"
        raise EvidenceError(msg)
    return int(result.stdout.strip())


def _commit_body(repo_root: Path, commit_sha: str) -> str:
    result = subprocess.run(
        ["git", "show", "-s", "--format=%B", commit_sha],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = f"git show failed for {commit_sha}"
        raise EvidenceError(msg)
    return result.stdout


def _changed_files(repo_root: Path, commit_sha: str) -> list[str]:
    result = subprocess.run(
        ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", commit_sha],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [line for line in result.stdout.splitlines() if line.strip()]


def _git_rev_parse(repo_root: Path, ref: str) -> str:
    result = subprocess.run(
        ["git", "rev-parse", ref],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = f"git rev-parse {ref} failed"
        raise EvidenceError(msg)
    return result.stdout.strip()
