"""Read and write lockstep version stamps across CircleAI delivery surfaces."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from circleai.release.semver import repo_root

_VERSION_ASSIGNMENT_RE = re.compile(r'__version__\s*=\s*["\']([^"\']+)["\']')


@dataclass(frozen=True)
class StampRecord:
    name: str
    path: Path
    value: str | None
    expected: str | None = None

    @property
    def ok(self) -> bool:
        if self.expected is None:
            return self.value is not None
        return self.value == self.expected


def version_file(root: Path | None = None) -> Path:
    return (root or repo_root()) / "src" / "circleai" / "_version.py"


def plugin_manifest_path(root: Path | None = None) -> Path:
    return (root or repo_root()) / "plugins" / "circleai" / ".cursor-plugin" / "plugin.json"


def marketplace_manifest_path(root: Path | None = None) -> Path:
    return (root or repo_root()) / ".cursor-plugin" / "marketplace.json"


def plugin_mcp_path(root: Path | None = None) -> Path:
    return (root or repo_root()) / "plugins" / "circleai" / "mcp.json"


def changelog_path(root: Path | None = None) -> Path:
    return (root or repo_root()) / "CHANGELOG.md"


def read_version(root: Path | None = None) -> str:
    path = version_file(root)
    text = path.read_text(encoding="utf-8")
    match = _VERSION_ASSIGNMENT_RE.search(text)
    if match is None:
        msg = f"Could not parse __version__ from {path}"
        raise ValueError(msg)
    return match.group(1)


def read_plugin_version(root: Path | None = None) -> str | None:
    path = plugin_manifest_path(root)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    value = data.get("version")
    return str(value) if value is not None else None


def read_marketplace_version(root: Path | None = None) -> str | None:
    path = marketplace_manifest_path(root)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    metadata = data.get("metadata") or {}
    value = metadata.get("version")
    return str(value) if value is not None else None


def read_expected_runtime_version(root: Path | None = None) -> str | None:
    path = plugin_mcp_path(root)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    servers = data.get("mcpServers") or {}
    circleai = servers.get("circleai") or {}
    env = circleai.get("env") or {}
    value = env.get("CIRCLEAI_EXPECTED_VERSION")
    return str(value) if value is not None else None


def write_version_file(version: str, root: Path | None = None) -> Path:
    path = version_file(root)
    path.write_text(
        (
            '"""CircleAI product version — single source of truth for lockstep release stamps."""\n\n'
            f'__version__ = "{version}"\n'
        ),
        encoding="utf-8",
    )
    return path


def write_plugin_version(version: str, root: Path | None = None) -> Path:
    path = plugin_manifest_path(root)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["version"] = version
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def write_marketplace_version(version: str, root: Path | None = None) -> Path:
    path = marketplace_manifest_path(root)
    data = json.loads(path.read_text(encoding="utf-8"))
    metadata = dict(data.get("metadata") or {})
    metadata["version"] = version
    data["metadata"] = metadata
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def write_expected_runtime_version(version: str, root: Path | None = None) -> Path:
    path = plugin_mcp_path(root)
    data = json.loads(path.read_text(encoding="utf-8"))
    servers = dict(data.get("mcpServers") or {})
    circleai = dict(servers.get("circleai") or {})
    env = dict(circleai.get("env") or {})
    env["CIRCLEAI_EXPECTED_VERSION"] = version
    circleai["env"] = env
    servers["circleai"] = circleai
    data["mcpServers"] = servers
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


def ensure_changelog_header(version: str, root: Path | None = None) -> Path:
    path = changelog_path(root)
    header = f"## [{version}] - Unreleased\n\n"
    if not path.is_file():
        body = (
            "# Changelog\n\n"
            "All notable changes to CircleAI are documented here.\n"
            "Format based on [Keep a Changelog](https://keepachangelog.com/).\n\n"
            f"{header}"
        )
        path.write_text(body, encoding="utf-8")
        return path

    text = path.read_text(encoding="utf-8")
    marker = f"## [{version}]"
    if marker in text:
        return path
    lines = text.splitlines(keepends=True)
    insert_at = 0
    for index, line in enumerate(lines):
        if line.startswith("## ["):
            insert_at = index
            break
    else:
        if not text.endswith("\n"):
            text += "\n"
        text += "\n" + header
        path.write_text(text, encoding="utf-8")
        return path

    lines.insert(insert_at, header)
    path.write_text("".join(lines), encoding="utf-8")
    return path


def write_all_stamps(version: str, root: Path | None = None) -> list[Path]:
    root = root or repo_root()
    written = [
        write_version_file(version, root),
        write_plugin_version(version, root),
        write_marketplace_version(version, root),
        write_expected_runtime_version(version, root),
        ensure_changelog_header(version, root),
    ]
    return written


def stamp_status(root: Path | None = None) -> list[StampRecord]:
    root = root or repo_root()
    source = read_version(root)
    return [
        StampRecord("version_file", version_file(root), source, source),
        StampRecord(
            "plugin_manifest",
            plugin_manifest_path(root),
            read_plugin_version(root),
            source,
        ),
        StampRecord(
            "marketplace_metadata",
            marketplace_manifest_path(root),
            read_marketplace_version(root),
            source,
        ),
        StampRecord(
            "plugin_mcp_expected",
            plugin_mcp_path(root),
            read_expected_runtime_version(root),
            source,
        ),
    ]


def check_stamps(root: Path | None = None) -> tuple[bool, list[StampRecord]]:
    records = stamp_status(root)
    return all(record.ok for record in records), records
