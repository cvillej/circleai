#!/usr/bin/env python3
"""Full S11 migration for domain CircleAI test modules."""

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
)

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


def add_workspace_store_param(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        name = match.group(1)
        params = match.group(2)
        if "workspace_store" in params:
            return match.group(0)
        uses_repo = "temp_git_repo" in params or "repo: Path" in params
        uses_seed = "_seed_sor" in text[match.end() : match.end() + 400] or "seed_sor(" in text[
            match.end() : match.end() + 400
        ]
        if not uses_repo and not uses_seed and not name.startswith("_seed"):
            return match.group(0)
        if name == "test_reject_silent_abandon_guard":
            return match.group(0)
        parts = [p.strip() for p in params.split(",") if p.strip()]
        parts.append("workspace_store: WorkspaceStore")
        return f"def {name}(\n    " + ",\n    ".join(parts) + ")"

    return re.sub(
        r"def ([a-z_][a-z0-9_]*)\(([^)]*)\)",
        repl,
        text,
        flags=re.IGNORECASE,
    )


def fix_helper_calls(text: str) -> str:
    helper_fixes = [
        (r"_seed_backlog\(integrity,", "_seed_backlog(temp_git_repo, workspace_store, integrity,"),
        (r"_seed_backlog\(integrity\)", "_seed_backlog(temp_git_repo, workspace_store, integrity)"),
        (r"_arm\(integrity,", "_arm(temp_git_repo, workspace_store, integrity,"),
        (r"_start\(integrity,", "_start(temp_git_repo, workspace_store, integrity,"),
        (r"_seed_claimed_slice\(temp_git_repo\)", "_seed_claimed_slice(temp_git_repo, workspace_store)"),
    ]
    for pattern, repl in helper_fixes:
        text = re.sub(pattern, repl, text)
    return text


def update_helper_defs(text: str) -> str:
    for name in ("_seed_backlog", "_arm", "_start", "_seed_slices", "_seed_claimed_slice"):
        pattern = rf"def {name}\(([^)]*)\)"
        match = re.search(pattern, text)
        if not match:
            continue
        params = match.group(1)
        if "temp_git_repo" in params:
            continue
        if name == "_seed_claimed_slice":
            new_params = "temp_git_repo: Path, workspace_store: WorkspaceStore"
        else:
            new_params = f"temp_git_repo: Path, workspace_store: WorkspaceStore, {params}"
        text = text.replace(f"def {name}({params})", f"def {name}({new_params})", 1)
    return text


def wrap_finish_on_result(text: str) -> str:
    for mutator in MUTATORS + (
        "integrity.run_durable_mutator",
        "integrity.apply_soft_draft",
        "integrity.fix_tree",
    ):
        pattern = rf"^(\s+)result = ({re.escape(mutator)}\()"
        if not re.search(pattern, text, flags=re.MULTILINE):
            continue

        lines = text.splitlines()
        new_lines: list[str] = []
        i = 0
        while i < len(lines):
            line = lines[i]
            m = re.match(pattern, line)
            if m and "finish(" not in lines[max(0, i - 1)]:
                indent = m.group(1)
                new_lines.append(f"{indent}result = finish(")
                new_lines.append(f"{indent}    temp_git_repo,")
                new_lines.append(f"{indent}    workspace_store,")
                new_lines.append(f"{indent}    {m.group(2)}")
                i += 1
                depth = 1
                while i < len(lines) and depth > 0:
                    cur = lines[i]
                    depth += cur.count("(") - cur.count(")")
                    if depth == 0:
                        new_lines.append(cur + ")")
                    else:
                        new_lines.append(cur)
                    i += 1
                continue
            new_lines.append(line)
            i += 1
        text = "\n".join(new_lines) + ("\n" if text.endswith("\n") else "")
    return text


def wrap_bare_backlog_upsert(text: str) -> str:
    pattern = r"^(\s+)backlog_upsert\("
    lines = text.splitlines()
    new_lines: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        m = re.match(pattern, line)
        if m and "result =" not in line and "finish(" not in (lines[i - 1] if i else ""):
            indent = m.group(1)
            new_lines.append(f"{indent}finish(")
            new_lines.append(f"{indent}    temp_git_repo,")
            new_lines.append(f"{indent}    workspace_store,")
            new_lines.append(f"{indent}    backlog_upsert(")
            i += 1
            depth = 1
            while i < len(lines) and depth > 0:
                cur = lines[i]
                depth += cur.count("(") - cur.count(")")
                if depth == 0:
                    new_lines.append(cur + "))")
                else:
                    new_lines.append(cur)
                i += 1
            continue
        new_lines.append(line)
        i += 1
    return "\n".join(new_lines) + ("\n" if text.endswith("\n") else "")


def add_rehydrate_after_write_tree(text: str) -> str:
    return re.sub(
        r"(write_tree_legacy\([^\n]+\))\n",
        r"\1\n    rehydrate_store(temp_git_repo, workspace_store)\n",
        text,
    )


def migrate(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    text = strip_helpers(text)
    text = add_imports(text)
    text = replace_symbols(text)
    text = update_helper_defs(text)
    text = fix_helper_calls(text)
    text = add_workspace_store_param(text)
    text = wrap_finish_on_result(text)
    text = wrap_bare_backlog_upsert(text)
    text = add_rehydrate_after_write_tree(text)
    path.write_text(text, encoding="utf-8")
    print(f"migrated {path.name}")


def main() -> None:
    for name in FILES:
        migrate(TESTS / name)


if __name__ == "__main__":
    main()
