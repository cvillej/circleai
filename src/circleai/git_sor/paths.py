"""Path helpers for ``.circleai/`` layout."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

CIRCLEAI_DIR = ".circleai"
MANIFEST_FILE = "manifest.json"
PLAN_FILE = "plan.json"
PITCHES_DIR = "pitches"
ADRS_DIR = "adrs"
DECISIONS_DIR = "decisions"
APPROVALS_DIR = "approvals"


def circleai_root(repo_root: Path) -> Path:
    return repo_root / CIRCLEAI_DIR


def manifest_path(repo_root: Path) -> Path:
    return circleai_root(repo_root) / MANIFEST_FILE


def plan_path(repo_root: Path) -> Path:
    return circleai_root(repo_root) / PLAN_FILE


def pitches_dir(repo_root: Path) -> Path:
    return circleai_root(repo_root) / PITCHES_DIR


def adrs_dir(repo_root: Path) -> Path:
    return circleai_root(repo_root) / ADRS_DIR


def decisions_dir(repo_root: Path) -> Path:
    return circleai_root(repo_root) / DECISIONS_DIR


def approvals_dir(repo_root: Path) -> Path:
    return circleai_root(repo_root) / APPROVALS_DIR


def pitch_path(repo_root: Path, pitch_id: str) -> Path:
    return pitches_dir(repo_root) / f"{pitch_id}.md"


def adr_path(repo_root: Path, adr_id: str) -> Path:
    return adrs_dir(repo_root) / f"{adr_id}.md"


def approval_path(repo_root: Path, approval_id: str) -> Path:
    return approvals_dir(repo_root) / f"{approval_id}.json"


def decision_path(repo_root: Path, filename: str) -> Path:
    return decisions_dir(repo_root) / filename


def relative_circleai_path(path: Path, repo_root: Path) -> str:
    """Return a path relative to ``.circleai/`` (e.g. ``plan.json``)."""
    circleai = circleai_root(repo_root)
    return path.relative_to(circleai).as_posix()


def decision_filename(entry_id: str, at: datetime) -> str:
    """Build ``<utc>-<id>.md`` filename for a decision log entry."""
    if at.tzinfo is None:
        at = at.replace(tzinfo=UTC)
    else:
        at = at.astimezone(UTC)
    utc = at.strftime("%Y%m%dT%H%M%SZ")
    return f"{utc}-{entry_id}.md"
