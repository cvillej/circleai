#!/usr/bin/env python3
"""Wrap mutator result assignments with finish(temp_git_repo, workspace_store, ...)."""

from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests" / "circleai"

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
    "integrity.run_durable_mutator",
    "integrity.apply_soft_draft",
    "integrity.fix_tree",
)

FILES = sys.argv[1:] or [
    "test_execution.py",
    "test_consent.py",
    "test_orientation.py",
    "test_knowledge.py",
    "test_host_enforcement.py",
]


def wrap_mutators(text: str) -> str:
    for mutator in MUTATORS:
        pattern = rf"^(\s+)result = ({re.escape(mutator)}\()"
        if not re.search(pattern, text, flags=re.MULTILINE):
            continue
        text = re.sub(
            pattern,
            rf"\1result = finish(\n\1    temp_git_repo,\n\1    workspace_store,\n\1    \2",
            text,
            flags=re.MULTILINE,
        )
        # Close finish( before trailing assertions - add one closing paren before blank line after call
        # Match finish-wrapped calls and ensure closing paren
    return text


def wrap_bare_mutators(text: str) -> str:
    """Wrap helper calls like backlog_upsert( without result =."""
    for mutator in ("backlog_upsert", "pitch_upsert", "propose_gate", "resolve_gate", "arm_dispatch"):
        pattern = rf"^(\s+)(?P<call>{mutator}\()"
        def repl(m: re.Match[str], mut=mutator) -> str:
            indent = m.group(1)
            if "finish(" in text[max(0, m.start()-80):m.start()]:
                return m.group(0)
            return (
                f"{indent}finish(\n{indent}    temp_git_repo,\n{indent}    workspace_store,\n"
                f"{indent}    {mut}("
            )
        text = re.sub(pattern, repl, text, flags=re.MULTILINE)
    return text


def balance_finish_parens(text: str) -> str:
    lines = text.splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        if "result = finish(" in line and line.strip().endswith("("):
            out.append(line)
            i += 1
            depth = 1
            block = [line]
            while i < len(lines) and depth > 0:
                cur = lines[i]
                block.append(cur)
                depth += cur.count("(") - cur.count(")")
                i += 1
            if depth == 0:
                block[-1] = block[-1] + ")"
            out.extend(block[1:])
            continue
        out.append(line)
        i += 1
    return "\n".join(out) + ("\n" if text.endswith("\n") else "")


def migrate(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    if "finish(" in text and "result = finish(" in text:
        return
    text = wrap_mutators(text)
    text = balance_finish_parens(text)
    path.write_text(text, encoding="utf-8")
    print(f"wrapped {path.name}")


def main() -> None:
    for name in FILES:
        path = TESTS / name
        if path.is_file():
            migrate(path)


if __name__ == "__main__":
    main()
