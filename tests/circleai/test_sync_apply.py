"""Unit tests for workspace apply helper (S09)."""

from __future__ import annotations

from pathlib import Path

import pytest

from circleai.models.sync import FileBundleEntry
from circleai.workspace.apply import ApplyError, apply_file_bundle
from circleai.workspace.checksums import sha256_file_content, verify_bundle_against_tree


def test_apply_file_bundle_writes_and_verifies_sha256(temp_git_repo: Path) -> None:
    content = '{"revision": 1}\n'
    entry = FileBundleEntry(
        path=".circleai/manifest.json",
        content=content,
        sha256=sha256_file_content(content),
    )

    written = apply_file_bundle(temp_git_repo, [entry])

    assert written == [temp_git_repo / ".circleai/manifest.json"]
    assert (temp_git_repo / ".circleai/manifest.json").read_text(encoding="utf-8") == content
    result = verify_bundle_against_tree(temp_git_repo, [entry])
    assert result.ok is True


def test_apply_file_bundle_rejects_sha256_mismatch(temp_git_repo: Path) -> None:
    entry = FileBundleEntry(
        path=".circleai/manifest.json",
        content='{"revision": 1}\n',
        sha256="0" * 64,
    )

    with pytest.raises(ApplyError, match="sha256 mismatch"):
        apply_file_bundle(temp_git_repo, [entry])

    assert not (temp_git_repo / ".circleai/manifest.json").exists()
