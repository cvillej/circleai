"""Git helpers for release cut."""

from __future__ import annotations

import subprocess
from pathlib import Path


def git_status_porcelain(root: Path) -> str:
    result = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def is_git_clean(root: Path) -> bool:
    return git_status_porcelain(root) == ""


def tag_exists(root: Path, tag: str) -> bool:
    result = subprocess.run(
        ["git", "rev-parse", "--verify", f"refs/tags/{tag}"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def create_annotated_tag(root: Path, tag: str, message: str) -> None:
    subprocess.run(
        ["git", "tag", "-a", tag, "-m", message],
        cwd=root,
        check=True,
    )


def commit_release(root: Path, version: str, paths: list[Path]) -> None:
    rel_paths = [str(path.relative_to(root)) for path in paths]
    subprocess.run(["git", "add", *rel_paths], cwd=root, check=True)
    subprocess.run(
        ["git", "commit", "-m", f"release: v{version}"],
        cwd=root,
        check=True,
    )
