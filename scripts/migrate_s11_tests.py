#!/usr/bin/env python3
"""One-shot migration helper for S11 agent-apply test cutover."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests" / "circleai"

DOMAIN_FILES = [
    "test_betting.py",
    "test_execution.py",
    "test_dispatch.py",
    "test_orientation.py",
    "test_consent.py",
    "test_knowledge.py",
    "test_host_enforcement.py",
    "test_process_memory.py",
]

HELPER_BLOCK = '''\
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import finish_envelope, integrity_with_store, seed_sor, write_tree_legacy


def _integrity(repo: Path, store: WorkspaceStore) -> PlanIntegrity:
    return integrity_with_store(repo, store)


def _finish(repo: Path, store: WorkspaceStore, result) -> None:
    finish_envelope(repo, store, result)
'''

COMMIT_README_RE = re.compile(
    r"\ndef _commit_readme\(repo: Path\) -> None:.*?\n\n",
    re.DOTALL,
)
INTEGRITY_RE = re.compile(
    r"\ndef _integrity\(repo: Path\) -> PlanIntegrity:\n"
    r"    return PlanIntegrity\(GitSorAdapter\(repo_root=repo\)\)\n\n",
)
SEED_SOR_RE = re.compile(
    r"\ndef _seed_sor\(repo: Path(?:, \* revision: int = 0)?\) -> PlanIntegrity:\n"
    r"    _commit_readme\(repo\)\n"
    r"    integrity = _integrity\(repo\)\n"
    r"    result = integrity\.run_durable_mutator\(\n"
    r"        action=\"seed\",\n"
    r"        expected_revision=(?:revision|0),\n"
    r"        mutate=lambda bundle: None,\n"
    r"    \)\n"
    r"    assert result\.ok is True\n"
    r"    return integrity\n\n",
)


def migrate_domain_file(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "from sync_test_helpers import" in text and "_seed_sor(" not in text:
        return

    text = COMMIT_README_RE.sub("\n", text, count=1)
    text = INTEGRITY_RE.sub("\n", text, count=1)
    text = SEED_SOR_RE.sub("\n", text, count=1)

    if "from sync_test_helpers import" not in text:
        anchor = "from circleai.plan_integrity import PlanIntegrity\n"
        if anchor not in text:
            anchor = "from circleai.plan_integrity import PlanIntegrity\n\n"
        text = text.replace(anchor, anchor + "\n" + HELPER_BLOCK)

    text = text.replace("_seed_sor(temp_git_repo)", "seed_sor(temp_git_repo, workspace_store)")
    text = text.replace("_integrity(temp_git_repo)", "integrity_with_store(temp_git_repo, workspace_store)")
    text = text.replace("_commit_readme(temp_git_repo)\n", "")
    text = text.replace("integrity._adapter.write_working_tree(", "write_tree_legacy(temp_git_repo, ")
    text = text.replace("GitSorAdapter(repo).write_working_tree(", "write_tree_legacy(repo, ")
    text = text.replace("GitSorAdapter(temp_git_repo).write_working_tree(", "write_tree_legacy(temp_git_repo, ")

    # Add workspace_store to test functions using temp_git_repo
    def add_fixture(match: re.Match[str]) -> str:
        sig = match.group(0)
        if "workspace_store" in sig:
            return sig
        if "temp_git_repo: Path" not in sig:
            return sig
        return sig.replace(
            "temp_git_repo: Path",
            "temp_git_repo: Path,\n    workspace_store: WorkspaceStore",
        )

    text = re.sub(
        r"def test_[a-z0-9_]+\([^)]*temp_git_repo: Path[^)]*\)",
        add_fixture,
        text,
        flags=re.DOTALL,
    )

    path.write_text(text, encoding="utf-8")


def main() -> None:
    for name in DOMAIN_FILES:
        path = TESTS / name
        if path.is_file():
            migrate_domain_file(path)
            print(f"migrated {name}")


if __name__ == "__main__":
    main()
