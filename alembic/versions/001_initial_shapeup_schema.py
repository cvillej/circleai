"""Initial shapeup schema (3NF) and horizon seed.

Revision ID: 001
Revises:
Create Date: 2026-08-08
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = "shapeup"


def upgrade() -> None:
    op.execute(sa.text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))

    op.create_table(
        "horizon",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=8), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.UniqueConstraint("code", name="uq_horizon_code"),
        schema=SCHEMA,
    )

    op.create_table(
        "cycle",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("starts_on", sa.Date(), nullable=False),
        sa.Column("ends_on", sa.Date(), nullable=False),
        sa.Column(
            "phase",
            sa.Enum(
                "shaping",
                "building",
                "cooldown",
                "closed",
                name="cycle_phase",
                schema=SCHEMA,
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.UniqueConstraint("name", name="uq_cycle_name"),
        schema=SCHEMA,
    )

    op.create_table(
        "pitch",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("external_id", sa.String(length=32), nullable=True),
        sa.Column("title", sa.String(length=256), nullable=False),
        sa.Column("problem", sa.Text(), nullable=False),
        sa.Column(
            "appetite",
            sa.Enum(
                "small_batch",
                "big_batch",
                name="appetite",
                schema=SCHEMA,
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("solution_md", sa.Text(), nullable=True),
        sa.Column("rabbit_holes_md", sa.Text(), nullable=True),
        sa.Column("no_gos_md", sa.Text(), nullable=True),
        sa.Column("done_when_md", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "raw",
                "shaped",
                "bet",
                "shelved",
                "done",
                "killed",
                name="pitch_status",
                schema=SCHEMA,
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("horizon_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["horizon_id"], [f"{SCHEMA}.horizon.id"], ondelete="RESTRICT"),
        sa.UniqueConstraint("external_id", name="uq_pitch_external_id"),
        schema=SCHEMA,
    )

    op.create_table(
        "bet",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("pitch_id", sa.Integer(), nullable=False),
        sa.Column("cycle_id", sa.Integer(), nullable=False),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "decision",
            sa.Enum(
                "bet",
                "pass",
                "reshape",
                name="bet_decision",
                schema=SCHEMA,
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "circuit_breaker",
            sa.Enum(
                "in_progress",
                "shipped",
                "cut_scope",
                "stopped",
                name="circuit_breaker",
                schema=SCHEMA,
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.ForeignKeyConstraint(["pitch_id"], [f"{SCHEMA}.pitch.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["cycle_id"], [f"{SCHEMA}.cycle.id"], ondelete="RESTRICT"),
        schema=SCHEMA,
    )

    op.create_table(
        "scope",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("bet_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "unstarted",
                "uphill",
                "downhill",
                "done",
                "cut",
                name="scope_status",
                schema=SCHEMA,
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.ForeignKeyConstraint(["bet_id"], [f"{SCHEMA}.bet.id"], ondelete="CASCADE"),
        schema=SCHEMA,
    )

    op.create_table(
        "hill_update",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scope_id", sa.Integer(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "phase",
            sa.Enum(
                "uphill",
                "downhill",
                name="hill_phase",
                schema=SCHEMA,
                native_enum=False,
            ),
            nullable=False,
        ),
        sa.Column("position_pct", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "position_pct IS NULL OR (position_pct >= 0 AND position_pct <= 100)",
            name="ck_hill_update_position_pct",
        ),
        sa.ForeignKeyConstraint(["scope_id"], [f"{SCHEMA}.scope.id"], ondelete="CASCADE"),
        schema=SCHEMA,
    )

    op.create_table(
        "decision_log",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("subject_type", sa.String(length=64), nullable=False),
        sa.Column("subject_id", sa.Integer(), nullable=False),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=64), nullable=False),
        sa.Column("body_md", sa.Text(), nullable=False),
        schema=SCHEMA,
    )

    horizon = sa.table(
        "horizon",
        sa.column("code", sa.String),
        sa.column("description", sa.Text),
        schema=SCHEMA,
    )
    op.bulk_insert(
        horizon,
        [
            {
                "code": "H1",
                "description": "Committed now: eval instrument + thin wedge tracer.",
            },
            {
                "code": "H2",
                "description": "Shaped soon: dual-store, barium, harness—after H1 path fidelity.",
            },
            {
                "code": "H3",
                "description": "Strategic intent: local MCP path tracer agents trust on real repos.",
            },
        ],
    )


def downgrade() -> None:
    op.drop_table("decision_log", schema=SCHEMA)
    op.drop_table("hill_update", schema=SCHEMA)
    op.drop_table("scope", schema=SCHEMA)
    op.drop_table("bet", schema=SCHEMA)
    op.drop_table("pitch", schema=SCHEMA)
    op.drop_table("cycle", schema=SCHEMA)
    op.drop_table("horizon", schema=SCHEMA)

    for enum_name in (
        "hill_phase",
        "scope_status",
        "circuit_breaker",
        "bet_decision",
        "pitch_status",
        "appetite",
        "cycle_phase",
    ):
        op.execute(sa.text(f"DROP TYPE IF EXISTS {SCHEMA}.{enum_name}"))

    op.execute(sa.text(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE"))
