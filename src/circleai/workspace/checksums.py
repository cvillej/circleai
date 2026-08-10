"""Locked checksum and verify helpers for agent-apply file bundles (S01)."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

from circleai.models.sync import FileBundleEntry


@dataclass(frozen=True)
class VerifyMismatch:
    """One path that failed bundle verification against the working tree."""

    path: str
    expected_sha256: str
    actual_sha256: str | None
    reason: str


@dataclass(frozen=True)
class VerifyResult:
    """Outcome of verifying a file bundle against repo tree bytes."""

    ok: bool
    mismatches: list[VerifyMismatch]


def sha256_file_content(content: str) -> str:
    """Return lowercase hex sha256 of UTF-8 encoded file content."""
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def compute_bundle_hash(entries: list[FileBundleEntry]) -> str:
    """Compute aggregate bundle_hash over sorted path/sha256 pairs (locked algorithm)."""
    buffer = bytearray()
    for entry in sorted(entries, key=lambda item: item.path):
        buffer.extend(f"{entry.path}\n{entry.sha256}\n".encode("utf-8"))
    return hashlib.sha256(buffer).hexdigest()


def verify_bundle_against_tree(
    repo_root: Path,
    entries: list[FileBundleEntry],
) -> VerifyResult:
    """Verify every bundle path exists on disk with matching sha256 content."""
    mismatches: list[VerifyMismatch] = []

    for entry in entries:
        file_path = repo_root / entry.path
        if not file_path.is_file():
            mismatches.append(
                VerifyMismatch(
                    path=entry.path,
                    expected_sha256=entry.sha256,
                    actual_sha256=None,
                    reason="missing",
                )
            )
            continue

        actual_content = file_path.read_text(encoding="utf-8")
        actual_sha256 = sha256_file_content(actual_content)
        if actual_sha256 != entry.sha256:
            mismatches.append(
                VerifyMismatch(
                    path=entry.path,
                    expected_sha256=entry.sha256,
                    actual_sha256=actual_sha256,
                    reason="content_mismatch",
                )
            )

    return VerifyResult(ok=not mismatches, mismatches=mismatches)
