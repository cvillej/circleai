"""Write migrated RepoPlanBundle to a target repo working tree."""

from __future__ import annotations

import subprocess
from pathlib import Path

from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.paths import circleai_root
from circleai.workspace.apply import apply_file_bundle
from circleai.workspace.bundle import render_file_bundle


def write_bundle_to_repo(repo_root: Path, bundle: RepoPlanBundle) -> list[Path]:
    """Render and write ``.circleai/`` artifacts under ``repo_root``."""
    repo_root = repo_root.resolve()
    circleai_root(repo_root).mkdir(parents=True, exist_ok=True)
    for sub in ("pitches", "approvals", "adrs", "decisions"):
        (circleai_root(repo_root) / sub).mkdir(parents=True, exist_ok=True)

    entries = render_file_bundle(bundle, repo_root)
    return apply_file_bundle(repo_root, entries)


def commit_sor(repo_root: Path, message: str) -> str:
    """Stage ``.circleai/`` and create one SOR commit; return HEAD sha."""
    repo_root = repo_root.resolve()
    subprocess.run(
        ["git", "add", ".circleai"],
        cwd=repo_root,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo_root,
        check=True,
        capture_output=True,
    )
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo_root,
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def migrate_shapeup_to_repo(
    sql_path: Path,
    repo_root: Path,
    *,
    commit: bool = False,
) -> RepoPlanBundle:
    """Migrate dump → write ``.circleai/``; optionally SOR-commit."""
    from circleai.migration.shapeup_to_circleai import migrate_shapeup_dump

    bundle = migrate_shapeup_dump(str(sql_path))
    write_bundle_to_repo(repo_root, bundle)

    if commit:
        sha = commit_sor(
            repo_root,
            "circleai: migrate Shape Up backup to RepoPlan [1]",
        )
        bundle.manifest.last_sor_sha = sha
        write_bundle_to_repo(repo_root, bundle)
        subprocess.run(
            ["git", "add", ".circleai"],
            cwd=repo_root,
            check=True,
            capture_output=True,
        )
        subprocess.run(
            ["git", "commit", "--amend", "--no-edit"],
            cwd=repo_root,
            check=True,
            capture_output=True,
        )

    return bundle
