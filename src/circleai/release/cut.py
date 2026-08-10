"""Release cut orchestration."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path

from circleai.issues.db import uow_scope
from circleai.release.git import (
    commit_release,
    create_annotated_tag,
    is_git_clean,
    tag_exists,
)
from circleai.release.semver import bump_version, git_tag_for_version, repo_root
from circleai.release.stamps import check_stamps, read_version, stamp_status, write_all_stamps
from circleai.releases.service import ReleaseService


@dataclass(frozen=True)
class CutResult:
    version: str
    git_tag: str
    written_paths: list[Path]
    committed: bool
    tagged: bool
    pg_recorded: bool
    dry_run: bool


def _run_plugin_sync(root: Path) -> None:
    script = root / "scripts" / "sync_cursor_plugin.py"
    subprocess.run(
        ["uv", "run", "python", str(script)],
        cwd=root,
        check=True,
    )


def _record_release_in_pg(version: str, git_tag: str) -> bool:
    try:
        with uow_scope() as session:
            service = ReleaseService(session)
            service.record_cut(version=version, git_tag=git_tag)
        return True
    except RuntimeError as exc:
        if "DATABASE_URL" in str(exc):
            return False
        raise


def cut_release(
    *,
    bump: str | None = None,
    set_version: str | None = None,
    root: Path | None = None,
    dry_run: bool = False,
    allow_dirty: bool = False,
    commit: bool = False,
    tag: bool = False,
    sync_plugin: bool = True,
    record_pg: bool = True,
) -> CutResult:
    root = root or repo_root()
    if bump is not None and set_version is not None:
        msg = "Specify either bump or set_version, not both."
        raise ValueError(msg)
    if bump is None and set_version is None:
        msg = "Specify bump (major|minor|patch) or set_version."
        raise ValueError(msg)

    current = read_version(root)
    next_version = set_version if set_version is not None else bump_version(current, bump)
    git_tag = git_tag_for_version(next_version)

    if dry_run:
        return CutResult(
            version=next_version,
            git_tag=git_tag,
            written_paths=[],
            committed=False,
            tagged=False,
            pg_recorded=False,
            dry_run=True,
        )

    if not allow_dirty and not is_git_clean(root):
        msg = "Working tree is dirty; commit/stash changes or pass --allow-dirty."
        raise RuntimeError(msg)
    if tag and tag_exists(root, git_tag):
        msg = f"Git tag already exists: {git_tag}"
        raise RuntimeError(msg)

    written = write_all_stamps(next_version, root)
    if sync_plugin:
        _run_plugin_sync(root)
        written.append(root / "plugins" / "circleai")

    ok, records = check_stamps(root)
    if not ok:
        drift = ", ".join(
            f"{record.name}={record.value!r}" for record in records if not record.ok
        )
        msg = f"Stamp check failed after cut: {drift}"
        raise RuntimeError(msg)

    committed = False
    if commit:
        commit_release(root, next_version, written)
        committed = True

    tagged = False
    if tag:
        create_annotated_tag(root, git_tag, f"release: v{next_version}")
        tagged = True

    pg_recorded = False
    if record_pg and tagged:
        pg_recorded = _record_release_in_pg(next_version, git_tag)

    return CutResult(
        version=next_version,
        git_tag=git_tag,
        written_paths=written,
        committed=committed,
        tagged=tagged,
        pg_recorded=pg_recorded,
        dry_run=False,
    )


def format_status(root: Path | None = None) -> str:
    root = root or repo_root()
    source = read_version(root)
    lines = [f"product_version={source}"]
    for record in stamp_status(root):
        status = "ok" if record.ok else "DRIFT"
        lines.append(f"{record.name}: {record.value!r} [{status}]")
    dirty = not is_git_clean(root)
    lines.append(f"git_clean={'yes' if not dirty else 'no'}")
    return "\n".join(lines)
