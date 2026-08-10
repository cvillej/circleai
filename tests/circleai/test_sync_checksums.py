"""Unit tests for sync checksum helpers (S01)."""

from __future__ import annotations

from pathlib import Path

import pytest

from circleai.models.enums import DirtyReason, WorkOrderAction
from circleai.models.sync import FileBundleEntry
from circleai.plan_integrity.dirty import work_order_action_for_dirty_reason
from circleai.workspace.checksums import (
    compute_bundle_hash,
    sha256_file_content,
    verify_bundle_against_tree,
)


def _entry(path: str, content: str) -> FileBundleEntry:
    return FileBundleEntry(path=path, content=content, sha256=sha256_file_content(content))


def test_sha256_file_content_is_lowercase_hex() -> None:
    digest = sha256_file_content("hello")
    assert digest == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert digest == digest.lower()


def test_compute_bundle_hash_is_deterministic() -> None:
    entries = [
        _entry(".circleai/plan.json", '{"revision": 1}'),
        _entry(".circleai/manifest.json", '{"revision": 1}'),
    ]
    first = compute_bundle_hash(entries)
    second = compute_bundle_hash(entries)
    assert first == second


def test_compute_bundle_hash_is_order_independent() -> None:
    entries_a = [
        _entry(".circleai/manifest.json", '{"revision": 1}'),
        _entry(".circleai/plan.json", '{"revision": 1}'),
    ]
    entries_b = [
        _entry(".circleai/plan.json", '{"revision": 1}'),
        _entry(".circleai/manifest.json", '{"revision": 1}'),
    ]
    assert compute_bundle_hash(entries_a) == compute_bundle_hash(entries_b)


def test_verify_bundle_against_tree_happy_path(tmp_path: Path) -> None:
    entries = [
        _entry(".circleai/plan.json", '{"revision": 1}'),
        _entry(".circleai/manifest.json", '{"revision": 1}'),
    ]
    for entry in entries:
        path = tmp_path / entry.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(entry.content, encoding="utf-8")

    result = verify_bundle_against_tree(tmp_path, entries)
    assert result.ok is True
    assert result.mismatches == []


def test_verify_bundle_against_tree_fails_on_byte_tamper(tmp_path: Path) -> None:
    entry = _entry(".circleai/plan.json", '{"revision": 1}')
    path = tmp_path / entry.path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{"revision": 2}', encoding="utf-8")

    result = verify_bundle_against_tree(tmp_path, [entry])
    assert result.ok is False
    assert len(result.mismatches) == 1
    assert result.mismatches[0].path == entry.path
    assert result.mismatches[0].reason == "content_mismatch"
    assert result.mismatches[0].expected_sha256 == entry.sha256
    assert result.mismatches[0].actual_sha256 is not None


def test_verify_bundle_against_tree_fails_on_partial_apply(tmp_path: Path) -> None:
    present = _entry(".circleai/plan.json", '{"revision": 1}')
    missing = _entry(".circleai/manifest.json", '{"revision": 1}')

    path = tmp_path / present.path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(present.content, encoding="utf-8")

    result = verify_bundle_against_tree(tmp_path, [present, missing])
    assert result.ok is False
    assert len(result.mismatches) == 1
    assert result.mismatches[0].path == missing.path
    assert result.mismatches[0].reason == "missing"
    assert result.mismatches[0].actual_sha256 is None


def test_work_order_action_for_apply_failed() -> None:
    assert (
        work_order_action_for_dirty_reason(DirtyReason.APPLY_FAILED)
        == WorkOrderAction.ORIENT_RELOAD
    )
