"""Typed application configuration loaded from the repo `.env` file only."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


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


class Settings(BaseSettings):
    """Runtime configuration for circleai Shape Up.

    Values are loaded from ``<repo>/.env`` only. Shell environment variables
    are intentionally ignored so local and agent runs behave the same.
    """

    model_config = SettingsConfigDict(
        env_file=env_file_path(),
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    postgres_user: str = Field(validation_alias="POSTGRES_USER")
    postgres_password: str = Field(validation_alias="POSTGRES_PASSWORD")
    postgres_db: str = Field(validation_alias="POSTGRES_DB")
    postgres_port: int = Field(validation_alias="POSTGRES_PORT")
    database_url: str = Field(validation_alias="DATABASE_URL")

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Exclude os.environ: `.env` is the single source (plus explicit init overrides).
        return (init_settings, dotenv_settings)


def load_settings(*, env_file: Path | None = None) -> Settings:
    path = env_file or env_file_path()
    if not path.exists():
        msg = (
            f"Missing {path}. Copy .env.example to .env and configure values "
            "before running circleai."
        )
        raise FileNotFoundError(msg)
    return Settings(_env_file=path)


@lru_cache
def get_settings() -> Settings:
    return load_settings()


def reset_settings_cache() -> None:
    """Clear cached settings (for tests)."""
    get_settings.cache_clear()
