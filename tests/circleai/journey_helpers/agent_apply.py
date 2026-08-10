"""Apply MCP/CLI file_bundle results during agent-apply journey tests (S10)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from circleai.models.sync import ApplyMode
from circleai.workspace.apply import apply_dict_file_bundle


def finish_mutator_result(repo: Path, result: dict[str, Any]) -> None:
    """Write file_bundle bytes and commit SOR when the transition is durable."""
    if not result.get("ok"):
        return
    if result.get("file_bundle"):
        apply_dict_file_bundle(repo, result)
    if result.get("apply_mode") == ApplyMode.DURABLE_TRANSITION.value:
        message = result.get("suggested_commit_message")
        if message:
            subprocess.run(
                ["git", "add", ".circleai"],
                cwd=repo,
                check=True,
                capture_output=True,
            )
            subprocess.run(
                ["git", "commit", "-m", message],
                cwd=repo,
                check=True,
                capture_output=True,
            )
