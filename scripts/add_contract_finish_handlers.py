#!/usr/bin/env python3
"""Add finish_handler after handle_* assignments in test_contracts.py."""

from __future__ import annotations

import ast
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "tests" / "circleai" / "test_contracts.py"

HANDLERS = {
    "handle_resolve_gate",
    "handle_arm_dispatch",
    "handle_start_slice",
    "handle_complete_slice",
    "handle_propose_gate",
    "handle_fail_fast",
    "handle_unblock",
}

BETTING = {"pitch_upsert", "pitch_mark_shaped"}


class FinishHandlerWrapper(ast.NodeTransformer):
    def visit_Assign(self, node: ast.Assign) -> ast.AST:
        self.generic_visit(node)
        if len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            return node
        if not isinstance(node.value, ast.Call):
            return node
        call = node.value
        name = None
        if isinstance(call.func, ast.Name):
            name = call.func.id
        elif isinstance(call.func, ast.Attribute):
            name = call.func.attr
        if name not in HANDLERS and name not in BETTING:
            return node
        target = node.targets[0].id
        finish = ast.Expr(
            value=ast.Call(
                func=ast.Name(id="finish_handler", ctx=ast.Load()),
                args=[
                    ast.Name(id="context", ctx=ast.Load()),
                    ast.Name(id="workspace_store", ctx=ast.Load()),
                    ast.Name(id=target, ctx=ast.Load()),
                ],
                keywords=[],
            )
        )
        return [node, finish]

    def visit_Expr(self, node: ast.Expr) -> ast.AST:
        self.generic_visit(node)
        if not isinstance(node.value, ast.Call):
            return node
        call = node.value
        name = call.func.id if isinstance(call.func, ast.Name) else getattr(call.func, "attr", None)
        if name not in BETTING:
            return node
        finish = ast.Expr(
            value=ast.Call(
                func=ast.Name(id="finish_handler", ctx=ast.Load()),
                args=[
                    ast.Name(id="context", ctx=ast.Load()),
                    ast.Name(id="workspace_store", ctx=ast.Load()),
                    call,
                ],
                keywords=[],
            )
        )
        return finish


def main() -> None:
    source = PATH.read_text(encoding="utf-8")
    tree = ast.parse(source)
    tree = FinishHandlerWrapper().visit(tree)
    ast.fix_missing_locations(tree)
    # Fix reject_context variable name in ADR test - use reject_context instead of context
    new_source = ast.unparse(tree)
    new_source = new_source.replace(
        "finish_handler(context, workspace_store, reject_result)",
        "finish_handler(reject_context, workspace_store, reject_result)",
    )
    new_source = new_source.replace(
        "finish_handler(context, workspace_store, propose_result)",
        "finish_handler(reject_context, workspace_store, propose_result)",
    )
    new_source = new_source.replace(
        "finish_handler(context, workspace_store, approve_result)",
        "finish_handler(reject_context, workspace_store, approve_result)",
    )
    PATH.write_text(new_source + "\n", encoding="utf-8")
    print("updated test_contracts.py")


if __name__ == "__main__":
    main()
