"""Apply MCP/CLI file_bundle results during agent-apply journey tests (S10)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import finish_envelope


def finish_mutator_result(
    repo: Path,
    store: WorkspaceStore,
    result: dict[str, Any],
) -> None:
    """Apply file_bundle bytes, verify pending, and commit SOR when durable."""
    finish_envelope(repo, store, result)
