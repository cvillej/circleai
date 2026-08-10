from __future__ import annotations

from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Integer, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from repomagic.db import Base

SCHEMA = "circleai"


class RepoWorkspace(Base):
    __tablename__ = "repo_workspace"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(primary_key=True)
    repo_root: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    git_toplevel: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    manifest: Mapped[WorkingManifest | None] = relationship(
        back_populates="workspace",
        uselist=False,
        cascade="all, delete-orphan",
    )
    plan: Mapped[WorkingPlan | None] = relationship(
        back_populates="workspace",
        uselist=False,
        cascade="all, delete-orphan",
    )
    documents: Mapped[list[WorkingDocument]] = relationship(
        back_populates="workspace",
        cascade="all, delete-orphan",
    )
    pending_apply: Mapped[PendingApply | None] = relationship(
        back_populates="workspace",
        uselist=False,
        cascade="all, delete-orphan",
    )


class WorkingManifest(Base):
    __tablename__ = "working_manifest"
    __table_args__ = {"schema": SCHEMA}

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.repo_workspace.id", ondelete="CASCADE"),
        primary_key=True,
    )
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_sor_sha: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_hashes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    indexes: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    workspace: Mapped[RepoWorkspace] = relationship(back_populates="manifest")


class WorkingPlan(Base):
    __tablename__ = "working_plan"
    __table_args__ = {"schema": SCHEMA}

    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.repo_workspace.id", ondelete="CASCADE"),
        primary_key=True,
    )
    dirty: Mapped[str] = mapped_column(Text, nullable=False)
    dirty_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    recovery: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    plan_document: Mapped[dict] = mapped_column(JSONB, nullable=False)
    synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    workspace: Mapped[RepoWorkspace] = relationship(back_populates="plan")


class WorkingDocument(Base):
    __tablename__ = "working_document"
    __table_args__ = (
        UniqueConstraint("workspace_id", "relative_path", name="uq_working_document_workspace_path"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.repo_workspace.id", ondelete="CASCADE"),
        nullable=False,
    )
    doc_kind: Mapped[str] = mapped_column(Text, nullable=False)
    doc_id: Mapped[str] = mapped_column(Text, nullable=False)
    relative_path: Mapped[str] = mapped_column(Text, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(Text, nullable=False)

    workspace: Mapped[RepoWorkspace] = relationship(back_populates="documents")


class PendingApply(Base):
    __tablename__ = "pending_apply"
    __table_args__ = (
        UniqueConstraint("workspace_id", name="uq_pending_apply_workspace"),
        {"schema": SCHEMA},
    )

    id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(
        ForeignKey(f"{SCHEMA}.repo_workspace.id", ondelete="CASCADE"),
        nullable=False,
    )
    bundle_hash: Mapped[str] = mapped_column(Text, nullable=False)
    apply_mode: Mapped[str] = mapped_column(Text, nullable=False)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    expected_revision_after: Mapped[int] = mapped_column(Integer, nullable=False)
    suggested_commit_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    files: Mapped[list] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    workspace: Mapped[RepoWorkspace] = relationship(back_populates="pending_apply")
