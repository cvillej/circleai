#!/usr/bin/env python3
"""Migrate domain CircleAI tests to agent-apply + workspace_store."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests" / "circleai"

IMPORT_BLOCK = """\
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import (
    commit_readme,
    finish,
    full_pitch_fields,
    seed_active_pitch,
    seed_shaped_pitch,
    seed_sor,
    write_tree_legacy,
)
"""

MUTATORS = (
    "pitch_upsert",
    "pitch_mark_shaped",
    "pitch_reorder",
    "patch_pitch",
    "replan_bet",
    "propose_gate",
    "resolve_gate",
    "arm_dispatch",
    "start_slice",
    "complete_slice",
    "fail_fast",
    "unblock",
    "backlog_upsert",
    "after_complete_or_release",
)

FILES = sys.argv[1:] or [
    "test_dispatch.py",
    "test_execution.py",
    "test_orientation.py",
    "test_consent.py",
    "test_knowledge.py",
    "test_host_enforcement.py",
]


def strip_local_helpers(text: str) -> str:
    patterns = [
        r"\ndef _commit_readme\(repo: Path\) -> None:.*?(?=\n\ndef |\nclass |\Z)",
        r"\ndef _integrity\(repo: Path\) -> PlanIntegrity:.*?(?=\n\ndef |\nclass |\Z)",
        r"\ndef _seed_sor\(repo: Path.*?\) -> PlanIntegrity:.*?(?=\n\ndef |\nclass |\Z)",
        r"\ndef _full_pitch_fields\(\) -> PitchFields:.*?(?=\n\ndef |\nclass |\Z)",
        r"\ndef _seed_shaped_pitch\(integrity: PlanIntegrity.*?\) -> int:.*?(?=\n\ndef |\nclass |\Z)",
        r"\ndef _seed_active_pitch\(integrity: PlanIntegrity.*?\) -> int:.*?(?=\n\ndef |\nclass |\Z)",
    ]
    for pattern in patterns:
        text = re.sub(pattern, "", text, flags=re.DOTALL)
    return text


def add_imports(text: str) -> str:
    if "from sync_test_helpers import" in text:
        return text
    anchor = "from circleai.plan_integrity import PlanIntegrity\n"
    if anchor not in text:
        return text
    return text.replace(anchor, anchor + "\n" + IMPORT_BLOCK)


def add_workspace_store(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        params = match.group(1)
        if "workspace_store" in params:
            return match.group(0)
        if "temp_git_repo" not in params:
            return match.group(0)
        if params.strip().endswith("("):
            return match.group(0)
        parts = [p.strip() for p in params.split(",") if p.strip()]
        if not any("temp_git_repo" in p for p in parts):
            return match.group(0)
        parts.append("workspace_store: WorkspaceStore")
        new_params = ",\n    ".join(parts)
        return f"def {match.group(2)}({new_params})"

    return re.sub(
        r"def (test_[a-z0-9_]+|_seed_[a-z0-9_]+)\(([^)]*)\)",
        repl,
        text,
        flags=re.DOTALL,
    )


def replace_calls(text: str) -> str:
    text = text.replace("_seed_sor(temp_git_repo)", "seed_sor(temp_git_repo, workspace_store)")
    text = text.replace("_seed_sor(repo)", "seed_sor(repo, workspace_store)")
    text = text.replace("_commit_readme(temp_git_repo)", "commit_readme(temp_git_repo)")
    text = text.replace("_commit_readme(repo)", "commit_readme(repo)")
    text = text.replace("_full_pitch_fields()", "full_pitch_fields()")
    text = text.replace(
        "_seed_shaped_pitch(integrity",
        "seed_shaped_pitch(temp_git_repo, workspace_store, integrity",
    )
    text = text.replace(
        "_seed_active_pitch(integrity",
        "seed_active_pitch(temp_git_repo, workspace_store, integrity",
    )
    text = text.replace("integrity._adapter.write_working_tree(", "write_tree_legacy(temp_git_repo, ")
    text = text.replace("GitSorAdapter(repo).write_working_tree(", "write_tree_legacy(repo, ")
    text = text.replace("GitSorAdapter(temp_git_repo).write_working_tree(", "write_tree_legacy(temp_git_repo, ")
    return text


def wrap_result_mutators(text: str) -> str:
    for mutator in MUTATORS:
        pattern = rf"(\n    result = {mutator}\()"
        if pattern.replace("\\", "") in text:
            # Only wrap bare `result = mutator(` not already wrapped in finish(
            text = re.sub(
                rf"(?<!\bfinish\(\s*\n        temp_git_repo,\s*\n        workspace_store,\s*\n        )(\n    result = {mutator}\()",
                r"\n    result = finish(\n        temp_git_repo,\n        workspace_store,\n        " + mutator + "(",
                text,
            )
            # Close finish( after the mutator call's closing paren at same indent
            # This is fragile; handle run_durable_mutator separately
    # run_durable_mutator and apply_soft_draft
    text = re.sub(
        r"\n    result = integrity\.(run_durable_mutator|apply_soft_draft|fix_tree)\(",
        r"\n    result = finish(\n        temp_git_repo,\n        workspace_store,\n        integrity.\1(",
        text,
    )
    return text


def fix_helper_signatures(text: str) -> str:
    for name in ("_seed_slices", "_seed_backlog", "_arm", "_start", "_seed_claimed_slice"):
        text = re.sub(
            rf"def {name}\(([^)]*)\)",
            lambda m, n=name: (
                f"def {n}(temp_git_repo: Path, workspace_store: WorkspaceStore, {m.group(1)})"
                if "temp_git_repo" not in m.group(1)
                else m.group(0)
            ),
            text,
        )
    return text


def migrate(path: Path) -> None:
    original = path.read_text(encoding="utf-8")
    text = original
    text = strip_local_helpers(text)
    text = add_imports(text)
    text = replace_calls(text)
    text = fix_helper_signatures(text)
    text = add_workspace_store(text)
    path.write_text(text, encoding="utf-8")
    print(f"migrated {path.name}")


def main() -> None:
    for name in FILES:
        path = TESTS / name
        if path.is_file():
            migrate(path)


if __name__ == "__main__":
    main()
