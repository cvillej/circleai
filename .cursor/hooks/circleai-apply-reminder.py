#!/usr/bin/env python3
"""Inject CircleAI file_bundle apply reminders after MCP mutators."""

from __future__ import annotations

import json
import sys

SOFT_DRAFT = (
    "Save the returned .circleai/ files to the repo working tree. "
    "No SOR commit required yet."
)
DURABLE_TEMPLATE = (
    'Save the returned .circleai/ files, then commit them: '
    'git add .circleai && git commit -m "{message}"'
)


def _parse_result(data: dict) -> dict | None:
    raw = data.get("result_json") or data.get("tool_output") or ""
    if not raw:
        return None
    if isinstance(raw, dict):
        return raw
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if not isinstance(parsed, dict):
        return None
    if "file_bundle" in parsed or "commit_reminder" in parsed:
        return parsed
    for item in parsed.get("content", []):
        if item.get("type") != "text":
            continue
        try:
            inner = json.loads(item["text"])
        except (json.JSONDecodeError, KeyError, TypeError):
            continue
        if isinstance(inner, dict):
            return inner
    return parsed


def _reminder(result: dict) -> str | None:
    if result.get("commit_reminder"):
        return str(result["commit_reminder"])
    apply_mode = result.get("apply_mode")
    if apply_mode == "soft_draft":
        return SOFT_DRAFT
    if apply_mode == "durable_transition":
        message = result.get("suggested_commit_message") or "circleai: transition"
        return DURABLE_TEMPLATE.format(message=message)
    if result.get("file_bundle"):
        return (
            "Write each file_bundle entry under .circleai/ exactly (match sha256). "
            "Follow commit_reminder if present."
        )
    return None


def main() -> None:
    data = json.load(sys.stdin)
    tool_name = data.get("tool_name", "")
    if tool_name and not tool_name.startswith("MCP") and "circleai" not in tool_name.lower():
        # postToolUse fires for all tools; only react to MCP-style names
        base = tool_name.split(":")[-1].strip()
        known = {
            "orient",
            "start_slice",
            "complete_slice",
            "fail_fast",
            "propose_gate",
            "pitch_upsert",
            "pitch_mark_shaped",
            "pitch_reorder",
            "patch_pitch",
            "backlog_upsert",
            "unblock",
        }
        if base not in known and not tool_name.startswith("MCP"):
            return

    result = _parse_result(data)
    if not result:
        return

    reminder = _reminder(result)
    if not reminder:
        return

    context = (
        "CircleAI apply reminder: "
        f"{reminder} "
        "Do not hand-edit .circleai/ outside the bundle. Re-call orient after apply."
    )
    print(json.dumps({"additional_context": context}))


if __name__ == "__main__":
    main()
