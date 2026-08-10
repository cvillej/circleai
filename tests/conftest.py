"""Shared pytest fixtures for CircleAI tests."""

from __future__ import annotations

import subprocess
from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from circleai.config import find_repo_root
from circleai.issues.db import (
    bind_uow_session,
    get_engine,
    get_session_factory,
    release_test_db_lease,
    try_acquire_test_db_lease,
)


@pytest.fixture
def temp_git_repo(tmp_path: Path) -> Path:
    """Initialize a temporary git repository with user identity configured."""
    repo = tmp_path / "repo"
    repo.mkdir()

    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "CircleAI Test"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@circleai.local"],
        cwd=repo,
        check=True,
        capture_output=True,
    )

    return repo


def _load_database_url() -> str:
    try:
        from repomagic.config import get_settings, reset_settings_cache

        reset_settings_cache()
        return get_settings().database_url
    except FileNotFoundError as exc:
        pytest.skip(f"Postgres tests require a repo .env file: {exc}")


def _database_is_reachable(database_url: str) -> None:
    engine = get_engine(database_url)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError as exc:
        pytest.skip(f"Postgres is not reachable at DATABASE_URL: {exc}")


@pytest.fixture(scope="session")
def postgres_test_lease(database_url: str) -> Generator[str, None, None]:
    """Exclusive session-scoped lease: one pytest process per DATABASE_URL."""
    engine = get_engine(database_url)
    connection = engine.connect()
    if not try_acquire_test_db_lease(connection, database_url):
        connection.close()
        pytest.fail(
            "Another pytest process holds the CircleAI test DB lease for this DATABASE_URL. "
            "Use one pytest process per DATABASE_URL."
        )
    try:
        yield database_url
    finally:
        release_test_db_lease(connection, database_url)
        connection.close()


@pytest.fixture(scope="session")
def migrated_database(postgres_test_lease: str) -> str:
    database_url = postgres_test_lease
    repo_root = find_repo_root()
    result = subprocess.run(
        ["uv", "run", "alembic", "upgrade", "head"],
        cwd=repo_root,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(
            "alembic upgrade head failed:\n"
            f"stdout:\n{result.stdout}\n"
            f"stderr:\n{result.stderr}"
        )
    return database_url


@pytest.fixture(scope="session")
def database_url() -> str:
    url = _load_database_url()
    _database_is_reachable(url)
    return url


@pytest.fixture
def db_session(migrated_database: str) -> Generator[Session, None, None]:
    factory = get_session_factory(migrated_database)
    session = factory()
    session.execute(
        text(
            "TRUNCATE circleai.pending_apply, circleai.working_document, "
            "circleai.working_plan, circleai.working_manifest, "
            "circleai.repo_workspace, circleai.issue, circleai.release CASCADE"
        )
    )
    session.commit()
    with bind_uow_session(session):
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


@pytest.fixture
def workspace_store(db_session: Session):
    from circleai.workspace.store import WorkspaceStore

    return WorkspaceStore(db_session)
