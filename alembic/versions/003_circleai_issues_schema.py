"""Add circleai issues schema (3NF lookup + issue lifecycle dates).

Revision ID: 003
Revises: 002
Create Date: 2026-08-10
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "003"
down_revision: Union[str, None] = "002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = "circleai"


def upgrade() -> None:
    op.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))

    op.create_table(
        "issue_type",
        sa.Column("code", sa.String(length=16), primary_key=True, nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        schema=SCHEMA,
    )

    op.create_table(
        "issue",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column(
            "type_code",
            sa.String(length=16),
            sa.ForeignKey(f"{SCHEMA}.issue_type.code"),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reporter_actor", sa.String(length=16), nullable=True),
        sa.Column("reporter_session_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "accepted_at IS NULL OR accepted_at >= requested_at",
            name="ck_issue_accepted_after_requested",
        ),
        sa.CheckConstraint(
            "completed_at IS NULL OR (accepted_at IS NOT NULL AND completed_at >= accepted_at)",
            name="ck_issue_complete_requires_accept",
        ),
        schema=SCHEMA,
    )

    issue_type = sa.table(
        "issue_type",
        sa.column("code", sa.String),
        sa.column("label", sa.Text),
        schema=SCHEMA,
    )
    op.bulk_insert(
        issue_type,
        [
            {"code": "bug", "label": "Bug"},
            {"code": "change", "label": "Change request"},
            {"code": "feature", "label": "Feature request"},
        ],
    )


def downgrade() -> None:
    op.drop_table("issue", schema=SCHEMA)
    op.drop_table("issue_type", schema=SCHEMA)
    op.execute(sa.text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
