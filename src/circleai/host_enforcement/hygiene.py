"""Hygiene path classification for host enforcement (C13)."""

from __future__ import annotations

from fnmatch import fnmatch


def is_pure_circleai(changed_files: list[str]) -> bool:
    """Return True when every changed path is under ``.circleai/``."""
    if not changed_files:
        return False
    return all(path.startswith(".circleai/") for path in changed_files)


def is_hygiene_path(path: str) -> bool:
    """Return True when ``path`` is allowlisted for no-active-bet product commits."""
    if path.startswith(".circleai/"):
        return True
    if fnmatch(path, "docs/*") or path.startswith("docs/"):
        return True
    if "/" not in path and path.endswith(".md"):
        return True
    return False


def all_hygiene(changed_files: list[str]) -> bool:
    """Return True when every changed path is hygiene-allowlisted."""
    if not changed_files:
        return True
    return all(is_hygiene_path(path) for path in changed_files)
