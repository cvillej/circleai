"""Add circleai workspace working-store schema (3NF).

Revision ID: 004
Revises: 003
Create Date: 2026-08-10
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "004"
down_revision: Union[str, None] = "003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = "circleai"


def upgrade() -> None:
    op.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))

    op.create_table(
        "repo_workspace",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("repo_root", sa.Text(), nullable=False),
        sa.Column("git_toplevel", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("repo_root", name="uq_repo_workspace_repo_root"),
        schema=SCHEMA,
    )

    op.create_table(
        "working_manifest",
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.repo_workspace.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_sor_sha", sa.Text(), nullable=True),
        sa.Column(
            "content_hashes",
            sa.dialects.postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "indexes",
            sa.dialects.postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        schema=SCHEMA,
    )

    op.create_table(
        "working_plan",
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.repo_workspace.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column("dirty", sa.Text(), nullable=False),
        sa.Column("dirty_reason", sa.Text(), nullable=True),
        sa.Column("recovery", sa.dialects.postgresql.JSONB(), nullable=True),
        sa.Column("plan_document", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        schema=SCHEMA,
    )

    op.create_table(
        "working_document",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.repo_workspace.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("doc_kind", sa.Text(), nullable=False),
        sa.Column("doc_id", sa.Text(), nullable=False),
        sa.Column("relative_path", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("content_sha256", sa.Text(), nullable=False),
        sa.UniqueConstraint(
            "workspace_id",
            "relative_path",
            name="uq_working_document_workspace_path",
        ),
        schema=SCHEMA,
    )

    op.create_table(
        "pending_apply",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "workspace_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.repo_workspace.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("bundle_hash", sa.Text(), nullable=False),
        sa.Column("apply_mode", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("expected_revision_after", sa.Integer(), nullable=False),
        sa.Column("suggested_commit_message", sa.Text(), nullable=True),
        sa.Column("files", sa.dialects.postgresql.JSONB(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", name="uq_pending_apply_workspace"),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("pending_apply", schema=SCHEMA)
    op.drop_table("working_document", schema=SCHEMA)
    op.drop_table("working_plan", schema=SCHEMA)
    op.drop_table("working_manifest", schema=SCHEMA)
    op.drop_table("repo_workspace", schema=SCHEMA)
