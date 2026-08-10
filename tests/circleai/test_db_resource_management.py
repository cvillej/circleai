"""RM01/RM02/RM04: shared Engine, UoW, Postgres timeouts, workspace locks."""

from __future__ import annotations

import subprocess
import threading
import time
from pathlib import Path
from uuid import UUID
from unittest.mock import patch

from sqlalchemy import select, text
from sqlalchemy.exc import OperationalError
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
from circleai.workspace.models import RepoWorkspace
from circleai.workspace.store import WorkspaceStore, normalize_repo_root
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


def _init_temp_repo(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init"], cwd=path, check=True, capture_output=True)
    subprocess.run(
        ["git", "config", "user.name", "CircleAI Test"],
        cwd=path,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "config", "user.email", "test@circleai.local"],
        cwd=path,
        check=True,
        capture_output=True,
    )
    return path


def test_lock_workspace_for_write_matches_get_or_create(
    database_url: str,
    postgres_test_lease: str,
    tmp_path: Path,
) -> None:
    repo = _init_temp_repo(tmp_path / "repo")
    factory = get_session_factory(database_url)
    session = factory()
    try:
        store = WorkspaceStore(session)
        created = store.get_or_create_workspace(repo)
        session.commit()
        locked = store.lock_workspace_for_write(repo)
        assert locked.id == created.id
        session.commit()
    finally:
        session.close()


def test_get_or_create_workspace_concurrent_first_touch(
    database_url: str,
    postgres_test_lease: str,
    tmp_path: Path,
) -> None:
    repo = _init_temp_repo(tmp_path / "repo")
    factory = get_session_factory(database_url)
    barrier = threading.Barrier(2)
    results: list[UUID] = []
    errors: list[Exception] = []

    def worker() -> None:
        session = factory()
        try:
            store = WorkspaceStore(session)
            barrier.wait(timeout=5)
            workspace = store.get_or_create_workspace(repo)
            results.append(workspace.id)
            session.commit()
        except Exception as exc:
            errors.append(exc)
        finally:
            session.close()

    threads = [threading.Thread(target=worker) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10)

    assert not errors, errors
    assert len(results) == 2
    assert results[0] == results[1]

    verify_session = factory()
    try:
        rows = verify_session.scalars(
            select(RepoWorkspace).where(
                RepoWorkspace.repo_root == normalize_repo_root(repo)
            )
        ).all()
        assert len(rows) == 1
        assert rows[0].id == results[0]
    finally:
        verify_session.close()


def test_multi_repo_for_update_does_not_block(
    database_url: str,
    postgres_test_lease: str,
    tmp_path: Path,
) -> None:
    repo_a = _init_temp_repo(tmp_path / "repo_a")
    repo_b = _init_temp_repo(tmp_path / "repo_b")
    factory = get_session_factory(database_url)
    a_locked = threading.Event()
    b_elapsed_ms: list[float] = []
    errors: list[Exception] = []

    def hold_repo_a() -> None:
        session = factory()
        try:
            store = WorkspaceStore(session)
            store.lock_workspace_for_write(repo_a)
            a_locked.set()
            time.sleep(0.4)
            session.commit()
        except Exception as exc:
            errors.append(exc)
        finally:
            session.close()

    def lock_repo_b() -> None:
        if not a_locked.wait(timeout=5):
            errors.append(TimeoutError("repo A lock not acquired"))
            return
        session = factory()
        try:
            store = WorkspaceStore(session)
            start = time.monotonic()
            store.lock_workspace_for_write(repo_b)
            b_elapsed_ms.append((time.monotonic() - start) * 1000)
            session.commit()
        except Exception as exc:
            errors.append(exc)
        finally:
            session.close()

    thread_a = threading.Thread(target=hold_repo_a)
    thread_b = threading.Thread(target=lock_repo_b)
    thread_a.start()
    thread_b.start()
    thread_a.join(timeout=10)
    thread_b.join(timeout=10)

    assert not errors, errors
    assert b_elapsed_ms
    assert b_elapsed_ms[0] < 200


def test_same_repo_for_update_contends_fail_fast(
    database_url: str,
    postgres_test_lease: str,
    tmp_path: Path,
) -> None:
    repo = _init_temp_repo(tmp_path / "repo")
    factory = get_session_factory(database_url)
    holder = factory()
    contender = factory()
    holder_ready = threading.Event()
    contender_error: list[Exception] = []

    try:
        holder_store = WorkspaceStore(holder)
        holder_store.get_or_create_workspace(repo)
        holder.commit()

        holder_store.lock_workspace_for_write(repo)
        holder_ready.set()

        def attempt_contending_lock() -> None:
            if not holder_ready.wait(timeout=5):
                contender_error.append(TimeoutError("holder not ready"))
                return
            store = WorkspaceStore(contender)
            start = time.monotonic()
            try:
                store.lock_workspace_for_write(repo)
                contender.commit()
            except OperationalError as exc:
                contender_error.append(exc)
            finally:
                elapsed = time.monotonic() - start
                assert elapsed < 8, "lock contention should fail within lock_timeout"

        thread = threading.Thread(target=attempt_contending_lock)
        thread.start()
        thread.join(timeout=10)

        assert len(contender_error) == 1
        assert isinstance(contender_error[0], OperationalError)
    finally:
        holder.rollback()
        holder.close()
        contender.close()
