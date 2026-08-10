"""RM01: shared Engine, Postgres timeouts, test DB lease."""

from __future__ import annotations

from sqlalchemy import text

from circleai.config import reset_settings_cache
from circleai.issues.db import (
    get_engine,
    get_session_factory,
    lease_keys_for_database_url,
    reset_engine_cache,
    try_acquire_test_db_lease,
)


def test_get_engine_is_process_singleton() -> None:
    reset_engine_cache()
    reset_settings_cache()
    url = "postgresql+psycopg://circleai@localhost/circleai_rm01_singleton"
    first = get_engine(url)
    second = get_engine(url)
    assert first is second
    other = get_engine("postgresql+psycopg://circleai@localhost/circleai_rm01_other")
    assert other is not first


def test_get_session_factory_reuses_engine() -> None:
    reset_engine_cache()
    url = "postgresql+psycopg://circleai@localhost/circleai_rm01_factory"
    factory_a = get_session_factory(url)
    factory_b = get_session_factory(url)
    assert factory_a is factory_b
    assert get_engine(url) is get_engine(url)


def test_test_db_lease_blocks_second_connection(database_url: str, postgres_test_lease: str) -> None:
    assert postgres_test_lease == database_url
    engine = get_engine(database_url)
    with engine.connect() as connection:
        acquired = try_acquire_test_db_lease(connection, database_url)
        assert acquired is False


def test_pg_timeouts_applied_on_connect(database_url: str, postgres_test_lease: str) -> None:
    engine = get_engine(database_url)
    with engine.connect() as connection:
        lock_timeout = connection.execute(text("SHOW lock_timeout")).scalar_one()
        statement_timeout = connection.execute(text("SHOW statement_timeout")).scalar_one()
    assert lock_timeout not in {None, "0", "0ms"}
    assert statement_timeout not in {None, "0", "0ms"}


def test_lease_keys_stable(database_url: str) -> None:
    assert lease_keys_for_database_url(database_url) == lease_keys_for_database_url(database_url)
