"""Repository root discovery and semver helpers for release cut."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from circleai.config import find_repo_root

_SEMVER_RE = re.compile(
    r"^(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)"
    r"(?:-(?P<prerelease>[0-9A-Za-z.-]+))?$"
)


@dataclass(frozen=True)
class SemVer:
    major: int
    minor: int
    patch: int
    prerelease: str | None = None

    def __str__(self) -> str:
        base = f"{self.major}.{self.minor}.{self.patch}"
        if self.prerelease:
            return f"{base}-{self.prerelease}"
        return base


def repo_root(start: Path | None = None) -> Path:
    if start is None:
        return find_repo_root()
    candidate = start.resolve()
    for path in (candidate, *candidate.parents):
        if (path / "pyproject.toml").exists():
            return path
    msg = f"Could not locate repository root from {start}"
    raise RuntimeError(msg)


def parse_semver(raw: str) -> SemVer:
    match = _SEMVER_RE.match(raw.strip())
    if match is None:
        msg = f"Invalid semver: {raw!r}"
        raise ValueError(msg)
    return SemVer(
        major=int(match.group("major")),
        minor=int(match.group("minor")),
        patch=int(match.group("patch")),
        prerelease=match.group("prerelease"),
    )


def bump_version(current: str, part: str) -> str:
    semver = parse_semver(current)
    if part == "major":
        return str(SemVer(semver.major + 1, 0, 0))
    if part == "minor":
        return str(SemVer(semver.major, semver.minor + 1, 0))
    if part == "patch":
        return str(SemVer(semver.major, semver.minor, semver.patch + 1))
    msg = f"Unsupported bump part: {part!r} (use major, minor, or patch)"
    raise ValueError(msg)


def git_tag_for_version(version: str) -> str:
    return f"v{version}"
