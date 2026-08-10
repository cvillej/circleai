#!/usr/bin/env python3
"""Safe partial S11 migration (no automatic finish wrapping)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests" / "circleai"

IMPORTS = """
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import (
    commit_readme,
    finish,
    full_pitch_fields,
    rehydrate_store,
    seed_active_pitch,
    seed_shaped_pitch,
    seed_sor,
    write_tree_legacy,
)
"""

FILES = sys.argv[1:] or [
    "test_execution.py",
    "test_consent.py",
    "test_orientation.py",
    "test_knowledge.py",
    "test_host_enforcement.py",
]


def strip_helpers(text: str) -> str:
    for name in (
        "_commit_readme",
        "_integrity",
        "_seed_sor",
        "_full_pitch_fields",
        "_seed_shaped_pitch",
        "_seed_active_pitch",
    ):
        text = re.sub(
            rf"\ndef {name}\([^)]*\).*?(?=\n\ndef |\nclass |\Z)",
            "",
            text,
            flags=re.DOTALL,
        )
    return text


def add_imports(text: str) -> str:
    if "from sync_test_helpers import" in text:
        return text
    return text.replace(
        "from circleai.plan_integrity import PlanIntegrity\n",
        "from circleai.plan_integrity import PlanIntegrity\n" + IMPORTS,
    )


def replace_symbols(text: str) -> str:
    repls = [
        ("_seed_sor(temp_git_repo)", "seed_sor(temp_git_repo, workspace_store)"),
        ("_seed_sor(repo)", "seed_sor(repo, workspace_store)"),
        ("_commit_readme(temp_git_repo)", "commit_readme(temp_git_repo)"),
        ("_commit_readme(repo)", "commit_readme(repo)"),
        ("_full_pitch_fields()", "full_pitch_fields()"),
        (
            "_seed_shaped_pitch(integrity",
            "seed_shaped_pitch(temp_git_repo, workspace_store, integrity",
        ),
        (
            "_seed_active_pitch(integrity",
            "seed_active_pitch(temp_git_repo, workspace_store, integrity",
        ),
        ("integrity._adapter.write_working_tree(", "write_tree_legacy(temp_git_repo, "),
        ("GitSorAdapter(repo).write_working_tree(", "write_tree_legacy(repo, "),
        ("GitSorAdapter(temp_git_repo).write_working_tree(", "write_tree_legacy(temp_git_repo, "),
    ]
    for old, new in repls:
        text = text.replace(old, new)
    return text


def add_workspace_store_to_tests(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        params = match.group(2)
        if "workspace_store" in params or name == "test_reject_silent_abandon_guard":
            return match.group(0)
        body_start = match.end()
        body = text[body_start : body_start + 500]
        if "temp_git_repo" not in params and "seed_sor(" not in body and "_seed_" not in body:
            return match.group(0)
        parts = [p.strip() for p in params.split(",") if p.strip()]
        parts.append("workspace_store: WorkspaceStore")
        return f"def {name}(\n    " + ",\n    ".join(parts) + ")"

    return re.sub(r"def (test_[a-z0-9_]+)\(([^)]*)\)", repl, text, flags=re.DOTALL)


def update_local_helpers(text: str) -> str:
    replacements = {
        "def _seed_backlog(integrity: PlanIntegrity": "def _seed_backlog(\n    temp_git_repo: Path,\n    workspace_store: WorkspaceStore,\n    integrity: PlanIntegrity",
        "def _arm(integrity: PlanIntegrity": "def _arm(\n    temp_git_repo: Path,\n    workspace_store: WorkspaceStore,\n    integrity: PlanIntegrity",
        "def _start(integrity: PlanIntegrity": "def _start(\n    temp_git_repo: Path,\n    workspace_store: WorkspaceStore,\n    integrity: PlanIntegrity",
        "def _seed_slices(integrity: PlanIntegrity": "def _seed_slices(\n    temp_git_repo: Path,\n    workspace_store: WorkspaceStore,\n    integrity: PlanIntegrity",
        "def _seed_claimed_slice(repo: Path)": "def _seed_claimed_slice(\n    temp_git_repo: Path, workspace_store: WorkspaceStore",
        "_seed_backlog(integrity,": "_seed_backlog(temp_git_repo, workspace_store, integrity,",
        "_seed_backlog(integrity)": "_seed_backlog(temp_git_repo, workspace_store, integrity)",
        "_arm(integrity,": "_arm(temp_git_repo, workspace_store, integrity,",
        "_start(integrity,": "_start(temp_git_repo, workspace_store, integrity,",
        "_seed_slices(integrity,": "_seed_slices(temp_git_repo, workspace_store, integrity,",
        "_seed_claimed_slice(temp_git_repo)": "_seed_claimed_slice(temp_git_repo, workspace_store)",
        "_seed_claimed_slice(repo)": "_seed_claimed_slice(repo, workspace_store)",
    }
    for old, new in replacements.items():
        text = text.replace(old, new)
    return text


def patch_helpers_with_finish(text: str) -> str:
    patches = [
        (
            "    backlog_upsert(\n        integrity,\n        slices=",
            "    finish(\n        temp_git_repo,\n        workspace_store,\n        backlog_upsert(\n            integrity,\n            slices=",
        ),
        (
            "        backlog_order=ids,\n    )\n",
            "            backlog_order=ids,\n        ),\n    )\n",
        ),
        (
            "    result = arm_dispatch(\n        integrity,",
            "    result = finish(\n        temp_git_repo,\n        workspace_store,\n        arm_dispatch(\n            integrity,",
        ),
        (
            "        slice_id=slice_id,\n    )\n    assert result.ok is True\n    return integrity._load_bundle().manifest.revision\n\n\ndef _product_commit",
            "            slice_id=slice_id,\n        ),\n    )\n    assert result.ok is True\n    return integrity._load_bundle().manifest.revision\n\n\ndef _product_commit",
        ),
        (
            "    result = start_slice(\n        integrity,",
            "    result = finish(\n        temp_git_repo,\n        workspace_store,\n        start_slice(\n            integrity,",
        ),
        (
            "        actor=Actor.AGENT,\n    )\n    assert result.ok is True\n    return integrity._load_bundle().manifest.revision\n",
            "            actor=Actor.AGENT,\n        ),\n    )\n    assert result.ok is True\n    return integrity._load_bundle().manifest.revision\n",
        ),
    ]
    for old, new in patches:
        if old in text:
            text = text.replace(old, new, 1)
    return text


def wrap_test_mutators(text: str) -> str:
    mutators = (
        "start_slice",
        "complete_slice",
        "fail_fast",
        "unblock",
        "propose_gate",
        "resolve_gate",
        "pitch_upsert",
        "pitch_mark_shaped",
        "pitch_reorder",
        "patch_pitch",
        "replan_bet",
        "arm_dispatch",
        "backlog_upsert",
        "integrity.run_durable_mutator",
        "integrity.apply_soft_draft",
        "integrity.fix_tree",
    )
    for mutator in mutators:
        old = f"    result = {mutator}("
        if old not in text or f"result = finish(\n        temp_git_repo,\n        workspace_store,\n        {mutator}(" in text:
            continue
        text = text.replace(
            old,
            f"    result = finish(\n        temp_git_repo,\n        workspace_store,\n        {mutator}(",
        )
        # Fix closing paren: naive replace of `\n    )\n\n    assert result.ok` patterns
        text = text.replace(
            f"        {mutator.split('.')[-1]}(",
            f"        {mutator}(",
        )
    # Add closing paren before assert after finish-wrapped calls - use regex
    text = re.sub(
        r"(finish\(\n        temp_git_repo,\n        workspace_store,\n        (?:integrity\.)?[a-z_]+\([^;]*?\n    \))\n(\n    assert result)",
        r"\1)\2",
        text,
        flags=re.DOTALL,
    )
    return text


def migrate(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    text = strip_helpers(text)
    text = add_imports(text)
    text = replace_symbols(text)
    text = update_local_helpers(text)
    text = add_workspace_store_to_tests(text)
    path.write_text(text, encoding="utf-8")
    print(f"migrated {path.name}")


def main() -> None:
    for name in FILES:
        migrate(TESTS / name)


if __name__ == "__main__":
    main()
