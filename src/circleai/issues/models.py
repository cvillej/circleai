from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from repomagic.db import Base

SCHEMA = "circleai"


class IssueType(Base):
    __tablename__ = "issue_type"
    __table_args__ = {"schema": SCHEMA}

    code: Mapped[str] = mapped_column(String(16), primary_key=True)
    label: Mapped[str] = mapped_column(Text, nullable=False)

    issues: Mapped[list["Issue"]] = relationship(back_populates="issue_type")


class Issue(Base):
    __tablename__ = "issue"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(primary_key=True)
    type_code: Mapped[str] = mapped_column(
        String(16),
        ForeignKey(f"{SCHEMA}.issue_type.code"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    accepted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    reporter_actor: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reporter_session_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_release_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.release.id"),
        nullable=True,
    )
    fixed_in_release_id: Mapped[UUID | None] = mapped_column(
        ForeignKey(f"{SCHEMA}.release.id"),
        nullable=True,
    )

    issue_type: Mapped[IssueType] = relationship(back_populates="issues")
    target_release: Mapped["Release | None"] = relationship(
        "Release",
        foreign_keys=[target_release_id],
    )
    fixed_in_release: Mapped["Release | None"] = relationship(
        "Release",
        foreign_keys=[fixed_in_release_id],
    )
