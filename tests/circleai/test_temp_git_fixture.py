"""Smoke tests for shared pytest fixtures."""

from __future__ import annotations

import subprocess
from pathlib import Path


def test_temp_git_repo_is_committable(temp_git_repo: Path) -> None:
    """The temp git fixture creates a repo that can commit."""
    readme = temp_git_repo / "README.md"
    readme.write_text("# test repo\n", encoding="utf-8")

    subprocess.run(["git", "add", "README.md"], cwd=temp_git_repo, check=True, capture_output=True)
    result = subprocess.run(
        ["git", "commit", "-m", "initial commit"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "initial commit" in result.stdout or result.returncode == 0

    head = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
        text=True,
    )
    assert len(head.stdout.strip()) == 40
