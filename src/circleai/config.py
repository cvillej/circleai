"""CircleAI runtime configuration (CIRCLEAI_* and DATABASE_URL)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def find_repo_root() -> Path:
    """Return the repository root (directory containing pyproject.toml)."""
    start = Path(__file__).resolve().parent
    for candidate in (start, *start.parents):
        if (candidate / "pyproject.toml").exists():
            return candidate
    msg = "Could not locate repository root (pyproject.toml not found)."
    raise RuntimeError(msg)


def env_file_path() -> Path:
    return find_repo_root() / ".env"


class CircleAISettings(BaseSettings):
    """Typed settings for CircleAI MCP server and CLI.

    Loads from environment variables and optional ``<repo>/.env``.
    Non-DB settings have defaults so import and smoke tests work without a full
    ``.env`` file.
    """

    model_config = SettingsConfigDict(
        env_file=env_file_path(),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    repo_root: Path | None = Field(default=None, validation_alias="CIRCLEAI_REPO_ROOT")
    git_committer_name: str = Field(
        default="CircleAI",
        validation_alias="CIRCLEAI_GIT_COMMITTER_NAME",
    )
    git_committer_email: str = Field(
        default="circleai@local",
        validation_alias="CIRCLEAI_GIT_COMMITTER_EMAIL",
    )
    lease_ttl_seconds: int = Field(
        default=14400,
        validation_alias="CIRCLEAI_LEASE_TTL_SECONDS",
    )
    db_lock_timeout_ms: int = Field(
        default=5000,
        validation_alias="CIRCLEAI_DB_LOCK_TIMEOUT_MS",
    )
    db_statement_timeout_ms: int = Field(
        default=30000,
        validation_alias="CIRCLEAI_DB_STATEMENT_TIMEOUT_MS",
    )
    database_url: str | None = Field(default=None, validation_alias="DATABASE_URL")
    log_level: str = Field(default="INFO", validation_alias="CIRCLEAI_LOG_LEVEL")
    log_dir: Path = Field(
        default_factory=lambda: find_repo_root() / "logs",
        validation_alias="CIRCLEAI_LOG_DIR",
    )
    log_to_stderr: bool = Field(default=True, validation_alias="CIRCLEAI_LOG_TO_STDERR")
    log_mcp_payload: bool = Field(
        default=False,
        validation_alias="CIRCLEAI_LOG_MCP_PAYLOAD",
    )
    otel_enabled: bool = Field(default=True, validation_alias="CIRCLEAI_OTEL_ENABLED")
    otel_endpoint: str = Field(
        default="http://localhost:4318",
        validation_alias="CIRCLEAI_OTEL_ENDPOINT",
    )


def load_settings(*, env_file: Path | None = None) -> CircleAISettings:
    """Load settings, optionally overriding the env file path."""
    if env_file is not None:
        return CircleAISettings(_env_file=env_file)
    return CircleAISettings()


@lru_cache
def get_settings() -> CircleAISettings:
    return load_settings()


def reset_settings_cache() -> None:
    """Clear cached settings (for tests)."""
    get_settings.cache_clear()
