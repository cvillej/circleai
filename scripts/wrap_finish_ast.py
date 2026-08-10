#!/usr/bin/env python3
"""AST-based finish() wrapper for test mutator calls."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TESTS = ROOT / "tests" / "circleai"

MUTATOR_NAMES = {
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
    "run_durable_mutator",
    "apply_soft_draft",
    "fix_tree",
}

FILES = sys.argv[1:] or [
    "test_execution.py",
    "test_consent.py",
    "test_orientation.py",
    "test_knowledge.py",
    "test_host_enforcement.py",
]


class FinishWrapper(ast.NodeTransformer):
    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        self.generic_visit(node)
        if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            return node
        if node.targets[0].id != "result":
            return node
        if not isinstance(node.value, ast.Call):
            return node
        call = node.value
        name = _call_name(call)
        if name not in MUTATOR_NAMES:
            return node
        if isinstance(call.func, ast.Name) and call.func.id == "finish":
            return node
        finish_call = ast.Call(
            func=ast.Name(id="finish", ctx=ast.Load()),
            args=[
                ast.Name(id="temp_git_repo", ctx=ast.Load()),
                ast.Name(id="workspace_store", ctx=ast.Load()),
                call,
            ],
            keywords=[],
        )
        return ast.copy_location(ast.Assign(targets=node.targets, value=finish_call), node)


def _call_name(call: ast.Call) -> str | None:
    if isinstance(call.func, ast.Name):
        return call.func.id
    if isinstance(call.func, ast.Attribute):
        return call.func.attr
    return None


class BareBacklogWrapper(ast.NodeTransformer):
    def visit_Expr(self, node: ast.Expr) -> ast.AST:
        self.generic_visit(node)
        if not isinstance(node.value, ast.Call):
            return node
        call = node.value
        if _call_name(call) != "backlog_upsert":
            return node
        finish_call = ast.Call(
            func=ast.Name(id="finish", ctx=ast.Load()),
            args=[
                ast.Name(id="temp_git_repo", ctx=ast.Load()),
                ast.Name(id="workspace_store", ctx=ast.Load()),
                call,
            ],
            keywords=[],
        )
        return ast.copy_location(ast.Expr(value=finish_call), node)


def wrap_file(path: Path) -> None:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    tree = FinishWrapper().visit(tree)
    tree = BareBacklogWrapper().visit(tree)
    ast.fix_missing_locations(tree)
    new_source = ast.unparse(tree)
    path.write_text(new_source + "\n", encoding="utf-8")
    print(f"wrapped {path.name}")


def main() -> None:
    for name in FILES:
        wrap_file(TESTS / name)


if __name__ == "__main__":
    main()
