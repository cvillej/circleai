#!/usr/bin/env python3
"""Wrap bare mutator expression statements with finish()."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests" / "circleai"

NAMES = {
    "pitch_upsert",
    "pitch_mark_shaped",
    "propose_gate",
    "resolve_gate",
    "arm_dispatch",
}


class WrapBareMutators(ast.NodeTransformer):
    def visit_Expr(self, node: ast.Expr) -> ast.AST:
        self.generic_visit(node)
        if not isinstance(node.value, ast.Call):
            return node
        call = node.value
        if isinstance(call.func, ast.Name) and call.func.id in NAMES:
            return ast.Expr(
                value=ast.Call(
                    func=ast.Name(id="finish", ctx=ast.Load()),
                    args=[
                        ast.Name(id="temp_git_repo", ctx=ast.Load()),
                        ast.Name(id="workspace_store", ctx=ast.Load()),
                        call,
                    ],
                    keywords=[],
                )
            )
        return node


def fix_seed_active_unpack(source: str) -> str:
    return source.replace(
        "revision, _ = seed_active_pitch(",
        "revision = seed_active_pitch(",
    )


def process(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    source = fix_seed_active_unpack(source)
    tree = ast.parse(source)
    tree = WrapBareMutators().visit(tree)
    ast.fix_missing_locations(tree)
    path.write_text(ast.unparse(tree) + "\n", encoding="utf-8")
    print(f"fixed {path.name}")


def main() -> None:
    names = sys.argv[1:] or [
        "test_consent.py",
        "test_orientation.py",
        "test_knowledge.py",
        "test_execution.py",
    ]
    for name in names:
        process(TESTS / name)


if __name__ == "__main__":
    main()
