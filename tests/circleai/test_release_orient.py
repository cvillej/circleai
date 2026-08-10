"""Tests for orient version mismatch warnings."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

from circleai import __version__
from circleai.orientation.service import _build_warnings
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import seed_sor


def test_orient_pack_includes_product_version(temp_git_repo: Path, workspace_store: WorkspaceStore) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    from circleai.orientation.service import orient

    envelope = orient(integrity._adapter, workspace_store=workspace_store)
    assert envelope.work_order is not None
    assert envelope.work_order.pack is not None
    assert envelope.work_order.pack["product_version"] == __version__


def test_build_warnings_reports_expected_version_mismatch(temp_git_repo: Path) -> None:
    from circleai.git_sor.adapter import GitSorAdapter

    adapter = GitSorAdapter(temp_git_repo)
    with patch.dict(os.environ, {"CIRCLEAI_EXPECTED_VERSION": "9.9.9"}):
        warnings = _build_warnings(adapter)
    assert any("version_mismatch" in warning for warning in warnings)
