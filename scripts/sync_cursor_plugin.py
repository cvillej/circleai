#!/usr/bin/env python3
"""Sync dogfood .cursor/ pack into plugins/circleai/ for Cursor Plugin distribution."""

from __future__ import annotations

import json
import shutil
import stat
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from circleai.release.stamps import read_version, write_expected_runtime_version

REPO_ROOT = Path(__file__).resolve().parent.parent
CURSOR_ROOT = REPO_ROOT / ".cursor"
PLUGIN_ROOT = REPO_ROOT / "plugins" / "circleai"

RULE_FILES = ("circleai.mdc", "circleai-sor.mdc")
HOOK_SCRIPTS = ("circleai-deny-human-mcp.py", "circleai-apply-reminder.py")

SKILL_INTRO_OLD = (
    "Read [docs/agent-intro.md](../../docs/agent-intro.md) for the full guide."
)
SKILL_INTRO_NEW = (
    "Read `docs/agent-intro.md` from your CircleAI install (`CIRCLEAI_INSTALL`) "
    "or from the controlled repo after `circleai cursor install` for the full guide."
)
SKILL_REF_OLD = "- [docs/agent-intro.md](../../docs/agent-intro.md) — canonical intro"
SKILL_REF_NEW = (
    "- `docs/agent-intro.md` at `CIRCLEAI_INSTALL` or in the controlled repo — canonical intro"
)


def _require(path: Path, label: str) -> None:
    if not path.exists():
        msg = f"missing {label}: {path}"
        raise SystemExit(msg)


def _adapt_skill_md(content: str) -> str:
    return content.replace(SKILL_INTRO_OLD, SKILL_INTRO_NEW).replace(
        SKILL_REF_OLD, SKILL_REF_NEW
    )


def _rewrite_hook_command(command: str) -> str:
    prefix = ".cursor/hooks/"
    if command.startswith(prefix):
        return f"./scripts/{command.removeprefix(prefix)}"
    return command


def _adapt_hooks_config(source: dict) -> dict:
    adapted = json.loads(json.dumps(source))

    def walk(node: object) -> None:
        if isinstance(node, dict):
            if "command" in node and isinstance(node["command"], str):
                node["command"] = _rewrite_hook_command(node["command"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(adapted)
    return adapted


def _copy_tree(src: Path, dst: Path, *, transform: Callable[[str], str] | None = None) -> None:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)
    if transform is None:
        return
    for path in dst.rglob("*"):
        if path.is_file() and path.suffix in {".md", ".mdc"}:
            path.write_text(transform(path.read_text(encoding="utf-8")), encoding="utf-8")


def _sync_rules() -> None:
    rules_dst = PLUGIN_ROOT / "rules"
    rules_dst.mkdir(parents=True, exist_ok=True)
    for name in RULE_FILES:
        src = CURSOR_ROOT / "rules" / name
        _require(src, "rule")
        shutil.copy2(src, rules_dst / name)


def _sync_skills() -> None:
    src = CURSOR_ROOT / "skills" / "circleai"
    dst = PLUGIN_ROOT / "skills" / "circleai"
    _require(src, "skill")
    _copy_tree(src, dst, transform=_adapt_skill_md)


def _sync_hook_scripts() -> None:
    scripts_dst = PLUGIN_ROOT / "scripts"
    if scripts_dst.exists():
        shutil.rmtree(scripts_dst)
    scripts_dst.mkdir(parents=True)
    for name in HOOK_SCRIPTS:
        src = CURSOR_ROOT / "hooks" / name
        _require(src, "hook script")
        dst = scripts_dst / name
        shutil.copy2(src, dst)
        dst.chmod(dst.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _sync_hooks_json() -> None:
    src = CURSOR_ROOT / "hooks.json"
    _require(src, "hooks.json")
    hooks_dst = PLUGIN_ROOT / "hooks"
    hooks_dst.mkdir(parents=True, exist_ok=True)
    source = json.loads(src.read_text(encoding="utf-8"))
    adapted = _adapt_hooks_config(source)
    (hooks_dst / "hooks.json").write_text(
        json.dumps(adapted, indent=2) + "\n",
        encoding="utf-8",
    )


def _sync_expected_runtime_version() -> None:
    write_expected_runtime_version(read_version(REPO_ROOT), REPO_ROOT)


def _verify_static_manifests() -> None:
    for rel in (
        ".cursor-plugin/plugin.json",
        "mcp.json",
        "README.md",
    ):
        path = PLUGIN_ROOT / rel
        _require(path, "plugin manifest")


def main() -> int:
    _require(CURSOR_ROOT, ".cursor pack")
    PLUGIN_ROOT.mkdir(parents=True, exist_ok=True)

    _sync_rules()
    _sync_skills()
    _sync_hook_scripts()
    _sync_hooks_json()
    _sync_expected_runtime_version()
    _verify_static_manifests()

    print(f"Synced Cursor pack -> {PLUGIN_ROOT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
