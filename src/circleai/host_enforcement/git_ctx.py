"""Git context helpers for hook and CI entrypoints (C13)."""

from __future__ import annotations

import subprocess
from pathlib import Path


def read_commit_message_file(path: Path) -> str:
    """Read a commit message from a git hook message file."""
    return path.read_text(encoding="utf-8")


def get_staged_files(repo_root: Path) -> list[str]:
    """Return paths staged for commit."""
    result = subprocess.run(
        ["git", "diff", "--cached", "--name-only"],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = result.stderr.strip() or "git diff --cached failed"
        raise RuntimeError(msg)
    return [line for line in result.stdout.splitlines() if line.strip()]


def get_commit_message(repo_root: Path, commit_sha: str) -> str:
    """Return the full commit message body for ``commit_sha``."""
    result = subprocess.run(
        ["git", "show", "-s", "--format=%B", commit_sha],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = result.stderr.strip() or f"git show failed for {commit_sha}"
        raise RuntimeError(msg)
    return result.stdout


def get_commit_files(repo_root: Path, commit_sha: str) -> list[str]:
    """Return changed file paths for ``commit_sha``."""
    result = subprocess.run(
        ["git", "diff-tree", "--no-commit-id", "--name-only", "-r", commit_sha],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = result.stderr.strip() or f"git diff-tree failed for {commit_sha}"
        raise RuntimeError(msg)
    return [line for line in result.stdout.splitlines() if line.strip()]


def find_git_toplevel(start: Path | None = None) -> Path:
    """Resolve git repository root from ``start`` or cwd."""
    cwd = start or Path.cwd()
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=cwd,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        msg = result.stderr.strip() or "not a git repository"
        raise RuntimeError(msg)
    return Path(result.stdout.strip())
