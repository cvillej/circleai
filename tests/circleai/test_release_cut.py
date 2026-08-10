"""Tests for release cut dry-run."""

from __future__ import annotations

from circleai.release.cut import cut_release


def test_cut_release_dry_run_patch() -> None:
    result = cut_release(bump="patch", dry_run=True)
    assert result.dry_run is True
    assert result.version == "0.1.1"
    assert result.git_tag == "v0.1.1"
    assert result.written_paths == []
