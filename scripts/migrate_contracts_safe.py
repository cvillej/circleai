#!/usr/bin/env python3
"""Safely migrate test_contracts.py for agent-apply cutover."""

from __future__ import annotations

import re
from pathlib import Path

PATH = Path(__file__).resolve().parents[1] / "tests" / "circleai" / "test_contracts.py"

HANDLERS = [
    "handle_resolve_gate",
    "handle_arm_dispatch",
    "handle_start_slice",
    "handle_complete_slice",
    "handle_propose_gate",
    "handle_fail_fast",
    "handle_unblock",
]


def main() -> None:
    text = PATH.read_text(encoding="utf-8")

    if "finish as finish_handler" not in text:
        text = text.replace(
            "from contract_helpers import (\n",
            "from contract_helpers import (\n    finish as finish_handler,\n",
        )
        text = text.replace(
            "from contract_helpers import finish as finish_handler,\n    finish as finish_handler,\n",
            "from contract_helpers import (\n    finish as finish_handler,\n",
        )

    if "from sync_test_helpers import" not in text:
        text = text.replace(
            "from contract_helpers import (",
            "from sync_test_helpers import rehydrate_store, write_tree_legacy\nfrom contract_helpers import (",
        )

    # Ensure WorkspaceStore import
    if "WorkspaceStore" not in text:
        text = text.replace(
            "from sqlalchemy.orm import Session\n",
            "from sqlalchemy.orm import Session\n\nfrom circleai.workspace.store import WorkspaceStore\n",
        )

    # Add workspace_store fixture to every test that uses temp_git_repo
    def add_ws(match: re.Match[str]) -> str:
        sig = match.group(0)
        if "workspace_store" in sig:
            return sig
        return sig.replace(
            "temp_git_repo: Path",
            "temp_git_repo: Path,\n    workspace_store: WorkspaceStore",
        )

    text = re.sub(
        r"def test_[a-z0-9_]+\([^)]*temp_git_repo: Path[^)]*\) -> None:",
        add_ws,
        text,
        flags=re.DOTALL,
    )

    # Update helper calls to pass store
    replacements = [
        ("seed_sor(temp_git_repo)", "seed_sor(temp_git_repo, workspace_store)"),
        ("seed_shaped_pitch(context)", "seed_shaped_pitch(context, workspace_store)"),
        ("seed_shaped_pitch(context,", "seed_shaped_pitch(context, workspace_store,"),
        ("propose_bet_gate(context)", "propose_bet_gate(context, workspace_store)"),
        ("propose_bet_gate(context,", "propose_bet_gate(context, workspace_store,"),
        ("seed_active_pitch(context)", "seed_active_pitch(context, workspace_store)"),
        ("seed_active_pitch(context,", "seed_active_pitch(context, workspace_store,"),
        ("seed_active_pitch(reject_context)", "seed_active_pitch(reject_context, workspace_store)"),
        ("seed_backlog(context)", "seed_backlog(context, workspace_store)"),
        ("seed_backlog(context,", "seed_backlog(context, workspace_store,"),
        ("seed_backlog(reject_context)", "seed_backlog(reject_context, workspace_store)"),
        ("arm(context, ", "arm(context, workspace_store, "),
        ("arm(reject_context, ", "arm(reject_context, workspace_store, "),
        ("start(context, ", "start(context, workspace_store, "),
        ("start(reject_context, ", "start(reject_context, workspace_store, "),
        (
            "GitSorAdapter(temp_git_repo).write_working_tree(bundle)",
            "write_tree_legacy(temp_git_repo, bundle)\n    rehydrate_store(temp_git_repo, workspace_store)",
        ),
    ]
    for old, new in replacements:
        text = text.replace(old, new)

    # Wrap pitch_upsert / pitch_mark_shaped in shape-intent test
    text = text.replace(
        "    pitch_upsert(\n        context.integrity,\n        pitch_id=\"p1\",\n        queue_position=0,\n        fields=full_pitch_fields(),\n    )",
        "    finish_handler(\n        context,\n        workspace_store,\n        pitch_upsert(\n            context.integrity,\n            pitch_id=\"p1\",\n            queue_position=0,\n            fields=full_pitch_fields(),\n        ),\n    )",
    )
    text = text.replace(
        "    pitch_mark_shaped(context.integrity, pitch_id=\"p1\", expected_revision=revision)",
        "    finish_handler(\n        context,\n        workspace_store,\n        pitch_mark_shaped(context.integrity, pitch_id=\"p1\", expected_revision=revision),\n    )",
    )

    # Insert finish_handler after successful handler assignments
    lines = text.splitlines(keepends=True)
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        m = re.match(r"^(\s+)([a-z_]+) = (handle_[a-z_]+)\(", line)
        if m and m.group(3) in HANDLERS:
            indent = m.group(1)
            var = m.group(2)
            # Find closing paren of the call
            depth = line.count("(") - line.count(")")
            j = i + 1
            while j < len(lines) and depth > 0:
                out.append(lines[j])
                depth += lines[j].count("(") - lines[j].count(")")
                j += 1
            # Determine context var from recent lines
            recent = "".join(out[-40:])
            if "reject_context" in recent and "reject_context = seed_sor" in recent:
                # Prefer reject_context only inside ADR reject test until seed_active_pitch(reject_context)
                ctx_name = "reject_context"
                # But if we already left reject-only section, use context
                if "seed_active_pitch(reject_context" in recent and var == "complete_result":
                    ctx_name = "reject_context"
            else:
                ctx_name = "context"
                if "reject_context =" in recent and "context =" not in recent.split("reject_context =")[-1]:
                    ctx_name = "reject_context"
            # Special-case: first ADR test uses reject_context throughout until later
            if "reject_context = seed_sor" in recent and "context = seed_sor" not in recent:
                ctx_name = "reject_context"
            out.append(f"{indent}finish_handler({ctx_name}, workspace_store, {var})\n")
            i = j
            continue
        # Bare handle_propose_gate without assignment
        if re.match(r"^(\s+)handle_propose_gate\(", line):
            indent = re.match(r"^(\s+)", line).group(1)
            depth = line.count("(") - line.count(")")
            # Rewrite as assignment
            out[-1] = line.replace("handle_propose_gate(", "propose_result = handle_propose_gate(", 1)
            j = i + 1
            while j < len(lines) and depth > 0:
                out.append(lines[j])
                depth += lines[j].count("(") - lines[j].count(")")
                j += 1
            ctx_name = "reject_context" if "reject_context" in "".join(out[-40:]) else "context"
            out.append(f"{indent}finish_handler({ctx_name}, workspace_store, propose_result)\n")
            i = j
            continue
        i += 1

    PATH.write_text("".join(out), encoding="utf-8")
    print("migrated test_contracts.py")


if __name__ == "__main__":
    main()
