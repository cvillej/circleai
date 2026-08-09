"""Add shapeup.pitch_dependency for sequencing recommendations.

Revision ID: 002
Revises: 001
Create Date: 2026-08-08
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "002"
down_revision: Union[str, None] = "001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = "shapeup"


def upgrade() -> None:
    op.create_table(
        "pitch_dependency",
        sa.Column(
            "pitch_id",
            sa.Integer(),
            sa.ForeignKey(f"{SCHEMA}.pitch.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.Column(
            "depends_on_pitch_id",
            sa.Integer(),
            sa.ForeignKey(f"{SCHEMA}.pitch.id", ondelete="CASCADE"),
            primary_key=True,
            nullable=False,
        ),
        sa.CheckConstraint(
            "pitch_id <> depends_on_pitch_id",
            name="ck_pitch_dependency_not_self",
        ),
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("pitch_dependency", schema=SCHEMA)
