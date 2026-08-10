"""Smoke tests for CircleAI package import and config."""

from __future__ import annotations

import circleai
from circleai.config import CircleAISettings, find_repo_root, load_settings


def test_package_version() -> None:
    assert circleai.__version__ == "0.1.0"


def test_settings_defaults_without_env_file() -> None:
    settings = CircleAISettings()
    assert settings.git_committer_name == "CircleAI"
    assert settings.git_committer_email == "circleai@local"
    assert settings.lease_ttl_seconds == 14400
    assert settings.repo_root is None
    # database_url may be loaded from repo .env when present
    assert settings.database_url is None or settings.database_url.startswith("postgresql")
    assert settings.log_level == "INFO"
    assert settings.log_dir == find_repo_root() / "logs"
    assert settings.log_to_stderr is True
    assert settings.log_mcp_payload is False
    assert settings.otel_enabled is True
    assert settings.otel_endpoint == "http://localhost:4318"


def test_load_settings() -> None:
    settings = load_settings()
    assert isinstance(settings, CircleAISettings)
