"""Postgres release records (supporting store; orthogonal to RepoPlan)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from uuid import UUID

from sqlalchemy import DateTime, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from repomagic.db import Base

SCHEMA = "circleai"


class ReleaseStatus(StrEnum):
    PLANNED = "planned"
    CUT = "cut"
    YANKED = "yanked"


class Release(Base):
    __tablename__ = "release"
    __table_args__ = (
        UniqueConstraint("version", name="uq_release_version"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    version: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    git_tag: Mapped[str | None] = mapped_column(String(64), nullable=True)
    cut_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
