#!/usr/bin/env python3
"""Deny CircleAI human-only MCP tools for agent sessions."""

from __future__ import annotations

import json
import sys

HUMAN_ONLY = frozenset(
    {
        "arm_dispatch",
        "resolve_gate",
        "fix_tree",
        "issue_accept",
        "issue_complete",
    }
)


def _tool_base_name(tool_name: str) -> str:
    return tool_name.split(":")[-1].strip()


def main() -> None:
    data = json.load(sys.stdin)
    base = _tool_base_name(data.get("tool_name", ""))
    if base in HUMAN_ONLY:
        print(
            json.dumps(
                {
                    "permission": "deny",
                    "user_message": f"CircleAI: {base} is human-only.",
                    "agent_message": (
                        f"You MUST NOT call {base}. This is a human HITL edge. "
                        "Ask the user to run the human CLI (`uv run circleai ...`) "
                        "or resolve the gate. See docs/agent-intro.md."
                    ),
                }
            )
        )
        return
    print(json.dumps({"permission": "allow"}))


if __name__ == "__main__":
    main()
