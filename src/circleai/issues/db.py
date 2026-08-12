from __future__ import annotations

import hashlib
import threading
from collections.abc import Generator
from contextlib import contextmanager
from contextvars import ContextVar, Token

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from circleai.config import get_settings
from circleai.logging.otel import start_span

_engines: dict[str, Engine] = {}
_session_factories: dict[str, sessionmaker[Session]] = {}
_cache_lock = threading.RLock()

_ambient_uow_session: ContextVar[Session | None] = ContextVar(
    "ambient_uow_session",
    default=None,
)


def get_database_url() -> str:
    database_url = get_settings().database_url
    if database_url is None:
        msg = "DATABASE_URL is not configured."
        raise RuntimeError(msg)
    return database_url


def _resolve_database_url(database_url: str | None) -> str:
    return database_url or get_database_url()


def _timeout_settings() -> tuple[int, int]:
    settings = get_settings()
    return settings.db_lock_timeout_ms, settings.db_statement_timeout_ms


def _engine_connect_args() -> dict[str, str]:
    lock_ms, statement_ms = _timeout_settings()
    return {
        "options": f"-c lock_timeout={lock_ms} -c statement_timeout={statement_ms}",
    }


def get_engine(database_url: str | None = None) -> Engine:
    """Return a process-scoped Engine (one pool per DATABASE_URL)."""
    url = _resolve_database_url(database_url)
    with _cache_lock:
        engine = _engines.get(url)
        if engine is None:
            engine = create_engine(
                url,
                pool_pre_ping=True,
                connect_args=_engine_connect_args(),
            )
            _engines[url] = engine
        return engine


def get_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    """Return a process-scoped sessionmaker bound to the shared Engine."""
    url = _resolve_database_url(database_url)
    with _cache_lock:
        factory = _session_factories.get(url)
        if factory is None:
            factory = sessionmaker(
                bind=get_engine(url),
                autoflush=False,
                autocommit=False,
            )
            _session_factories[url] = factory
        return factory


def create_db_engine(database_url: str | None = None) -> Engine:
    """Backward-compatible alias for :func:`get_engine`."""
    return get_engine(database_url)


def create_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    """Backward-compatible alias for :func:`get_session_factory`."""
    return get_session_factory(database_url)


def reset_engine_cache() -> None:
    """Dispose cached engines (tests only)."""
    with _cache_lock:
        for engine in _engines.values():
            engine.dispose()
        _engines.clear()
        _session_factories.clear()


def lease_keys_for_database_url(database_url: str) -> tuple[int, int]:
    """Stable advisory-lock keys for pytest exclusivity on a DATABASE_URL."""
    digest = hashlib.sha256(f"circleai-test-lease:{database_url}".encode()).digest()
    return (
        int.from_bytes(digest[0:4], "big", signed=True),
        int.from_bytes(digest[4:8], "big", signed=True),
    )


def try_acquire_test_db_lease(connection, database_url: str) -> bool:
    """Attempt a non-blocking pytest DB lease (Postgres advisory lock)."""
    key1, key2 = lease_keys_for_database_url(database_url)
    return bool(
        connection.execute(
            text("SELECT pg_try_advisory_lock(:key1, :key2)"),
            {"key1": key1, "key2": key2},
        ).scalar()
    )


def release_test_db_lease(connection, database_url: str) -> None:
    """Release the pytest DB lease held on this connection."""
    key1, key2 = lease_keys_for_database_url(database_url)
    connection.execute(
        text("SELECT pg_advisory_unlock(:key1, :key2)"),
        {"key1": key1, "key2": key2},
    )


def current_uow_session() -> Session | None:
    """Return the ambient Unit-of-Work Session for this context, if any."""
    return _ambient_uow_session.get()


@contextmanager
def bind_uow_session(session: Session) -> Generator[Session, None, None]:
    """Bind an existing Session as the ambient UoW (tests: fixture owns commit/close)."""
    token: Token[Session | None] = _ambient_uow_session.set(session)
    try:
        yield session
    finally:
        _ambient_uow_session.reset(token)


@contextmanager
def uow_scope(database_url: str | None = None) -> Generator[Session, None, None]:
    """One Session per request; join ambient Session when already bound."""
    existing = _ambient_uow_session.get()
    if existing is not None:
        yield existing
        return

    with start_span("circleai.db.uow"):
        factory = get_session_factory(database_url)
        session = factory()
        token = _ambient_uow_session.set(session)
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            _ambient_uow_session.reset(token)
            session.close()


@contextmanager
def session_scope(database_url: str | None = None) -> Generator[Session, None, None]:
    """Legacy alias: join or open request-scoped UoW."""
    with uow_scope(database_url) as session:
        yield session
