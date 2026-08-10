"""Tests for lockstep release stamps."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from circleai.release.semver import bump_version, git_tag_for_version, parse_semver
from circleai.release.stamps import (
    check_stamps,
    read_version,
    write_all_stamps,
)


def test_parse_and_bump_semver() -> None:
    assert str(parse_semver("0.1.0")) == "0.1.0"
    assert bump_version("0.1.0", "patch") == "0.1.1"
    assert bump_version("0.1.0", "minor") == "0.2.0"
    assert bump_version("0.1.0", "major") == "1.0.0"
    assert git_tag_for_version("0.2.0") == "v0.2.0"


def test_check_stamps_passes_on_repo_root() -> None:
    ok, records = check_stamps()
    assert ok is True
    assert {record.name for record in records} == {
        "version_file",
        "plugin_manifest",
        "marketplace_metadata",
        "plugin_mcp_expected",
    }


def test_write_all_stamps_updates_plugin_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
    version_file = repo / "src" / "circleai"
    version_file.mkdir(parents=True)
    (version_file / "_version.py").write_text(
        '"""version"""\n\n__version__ = "0.1.0"\n',
        encoding="utf-8",
    )

    plugin_dir = repo / "plugins" / "circleai" / ".cursor-plugin"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps({"name": "circleai", "version": "0.1.0"}) + "\n",
        encoding="utf-8",
    )
    (repo / "plugins" / "circleai" / "mcp.json").write_text(
        json.dumps({"mcpServers": {"circleai": {"command": "uv"}}}) + "\n",
        encoding="utf-8",
    )
    marketplace_dir = repo / ".cursor-plugin"
    marketplace_dir.mkdir()
    (marketplace_dir / "marketplace.json").write_text(
        json.dumps({"metadata": {"description": "test"}}) + "\n",
        encoding="utf-8",
    )

    monkeypatch.setattr("circleai.release.stamps.repo_root", lambda start=None: repo)
    write_all_stamps("0.1.1", repo)

    assert read_version(repo) == "0.1.1"
    plugin = json.loads((plugin_dir / "plugin.json").read_text(encoding="utf-8"))
    assert plugin["version"] == "0.1.1"


def test_check_stamps_detects_plugin_drift(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='test'\n", encoding="utf-8")
    version_dir = repo / "src" / "circleai"
    version_dir.mkdir(parents=True)
    (version_dir / "_version.py").write_text(
        '"""version"""\n\n__version__ = "0.1.0"\n',
        encoding="utf-8",
    )
    plugin_dir = repo / "plugins" / "circleai" / ".cursor-plugin"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "plugin.json").write_text(
        json.dumps({"name": "circleai", "version": "9.9.9"}) + "\n",
        encoding="utf-8",
    )
    (repo / "plugins" / "circleai" / "mcp.json").write_text("{}", encoding="utf-8")
    marketplace_dir = repo / ".cursor-plugin"
    marketplace_dir.mkdir()
    (marketplace_dir / "marketplace.json").write_text("{}", encoding="utf-8")

    monkeypatch.setattr("circleai.release.stamps.repo_root", lambda start=None: repo)
    ok, records = check_stamps(repo)
    assert ok is False
    plugin_record = next(record for record in records if record.name == "plugin_manifest")
    assert plugin_record.value == "9.9.9"
