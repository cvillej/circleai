"""RM01/RM02: shared Engine, UoW, Postgres timeouts, test DB lease."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from sqlalchemy import text
from sqlalchemy.orm import Session

from circleai.config import reset_settings_cache
from circleai.issues.db import (
    bind_uow_session,
    current_uow_session,
    get_engine,
    get_session_factory,
    lease_keys_for_database_url,
    reset_engine_cache,
    try_acquire_test_db_lease,
    uow_scope,
)
from circleai.plan_integrity import PlanIntegrity
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import handle_pitch_upsert
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import commit_readme, integrity_with_store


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


def test_uow_scope_joins_bound_session(db_session: Session) -> None:
    with bind_uow_session(db_session):
        with uow_scope() as joined:
            assert joined is db_session
            assert current_uow_session() is db_session


def test_handler_mutate_and_finalize_share_session(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    commit_readme(temp_git_repo)
    ctx = TransitionContext(
        adapter=TransitionContext.from_repo(temp_git_repo).adapter,
        integrity=integrity_with_store(temp_git_repo, workspace_store),
    )
    session_ids: list[int] = []
    original_init = WorkspaceStore.__init__

    def tracking_init(self, session, *args, **kwargs) -> None:
        session_ids.append(id(session))
        original_init(self, session, *args, **kwargs)

    with patch.object(WorkspaceStore, "__init__", tracking_init):
        response = handle_pitch_upsert(
            ctx,
            actor="agent",
            pitch_id="p1",
            queue_position=0,
            fields={"problem": "Draft pitch"},
        )

    assert response["ok"] is True
    assert len(session_ids) >= 2
    assert len(set(session_ids)) == 1
