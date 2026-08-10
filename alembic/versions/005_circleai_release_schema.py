"""Add circleai.release table and issue release foreign keys.

Revision ID: 005
Revises: 004
Create Date: 2026-08-10
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "005"
down_revision: Union[str, None] = "004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = "circleai"


def upgrade() -> None:
    op.create_table(
        "release",
        sa.Column("id", sa.Uuid(), primary_key=True, nullable=False),
        sa.Column("version", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("git_tag", sa.String(length=64), nullable=True),
        sa.Column("cut_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("notes", sa.Text(), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('planned', 'cut', 'yanked')",
            name="ck_release_status",
        ),
        sa.UniqueConstraint("version", name="uq_release_version"),
        schema=SCHEMA,
    )

    op.add_column(
        "issue",
        sa.Column(
            "target_release_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.release.id"),
            nullable=True,
        ),
        schema=SCHEMA,
    )
    op.add_column(
        "issue",
        sa.Column(
            "fixed_in_release_id",
            sa.Uuid(),
            sa.ForeignKey(f"{SCHEMA}.release.id"),
            nullable=True,
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_column("issue", "fixed_in_release_id", schema=SCHEMA)
    op.drop_column("issue", "target_release_id", schema=SCHEMA)
    op.drop_table("release", schema=SCHEMA)
