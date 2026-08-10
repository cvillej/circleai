from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from circleai.config import get_settings


def get_database_url() -> str:
    database_url = get_settings().database_url
    if database_url is None:
        msg = "DATABASE_URL is not configured."
        raise RuntimeError(msg)
    return database_url


def create_db_engine(database_url: str | None = None):
    url = database_url or get_database_url()
    return create_engine(url, pool_pre_ping=True)


def create_session_factory(database_url: str | None = None) -> sessionmaker[Session]:
    engine = create_db_engine(database_url)
    return sessionmaker(bind=engine, autoflush=False, autocommit=False)


@contextmanager
def session_scope(database_url: str | None = None) -> Generator[Session, None, None]:
    factory = create_session_factory(database_url)
    session = factory()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
