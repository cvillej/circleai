from __future__ import annotations

import enum
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from repomagic.db import Base


class Appetite(str, enum.Enum):
    SMALL_BATCH = "small_batch"
    BIG_BATCH = "big_batch"


class CyclePhase(str, enum.Enum):
    SHAPING = "shaping"
    BUILDING = "building"
    COOLDOWN = "cooldown"
    CLOSED = "closed"


class PitchStatus(str, enum.Enum):
    RAW = "raw"
    SHAPED = "shaped"
    BET = "bet"
    SHELVED = "shelved"
    DONE = "done"
    KILLED = "killed"


class BetDecision(str, enum.Enum):
    BET = "bet"
    PASS = "pass"
    RESHAPE = "reshape"


class CircuitBreaker(str, enum.Enum):
    IN_PROGRESS = "in_progress"
    SHIPPED = "shipped"
    CUT_SCOPE = "cut_scope"
    STOPPED = "stopped"


class ScopeStatus(str, enum.Enum):
    UNSTARTED = "unstarted"
    UPHILL = "uphill"
    DOWNHILL = "downhill"
    DONE = "done"
    CUT = "cut"


class HillPhase(str, enum.Enum):
    UPHILL = "uphill"
    DOWNHILL = "downhill"


class Horizon(Base):
    __tablename__ = "horizon"
    __table_args__ = (
        UniqueConstraint("code", name="uq_horizon_code"),
        {"schema": "shapeup"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(8), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)

    pitches: Mapped[list[Pitch]] = relationship(back_populates="horizon")


class Cycle(Base):
    __tablename__ = "cycle"
    __table_args__ = {"schema": "shapeup"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    starts_on: Mapped[date] = mapped_column(Date, nullable=False)
    ends_on: Mapped[date] = mapped_column(Date, nullable=False)
    phase: Mapped[CyclePhase] = mapped_column(
        Enum(CyclePhase, name="cycle_phase", schema="shapeup", native_enum=False),
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    bets: Mapped[list[Bet]] = relationship(back_populates="cycle")


class Pitch(Base):
    __tablename__ = "pitch"
    __table_args__ = {"schema": "shapeup"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    external_id: Mapped[str | None] = mapped_column(String(32), unique=True)
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    problem: Mapped[str] = mapped_column(Text, nullable=False)
    appetite: Mapped[Appetite] = mapped_column(
        Enum(Appetite, name="appetite", schema="shapeup", native_enum=False),
        nullable=False,
    )
    solution_md: Mapped[str | None] = mapped_column(Text)
    rabbit_holes_md: Mapped[str | None] = mapped_column(Text)
    no_gos_md: Mapped[str | None] = mapped_column(Text)
    done_when_md: Mapped[str | None] = mapped_column(Text)
    status: Mapped[PitchStatus] = mapped_column(
        Enum(PitchStatus, name="pitch_status", schema="shapeup", native_enum=False),
        nullable=False,
        default=PitchStatus.RAW,
    )
    horizon_id: Mapped[int] = mapped_column(
        ForeignKey("shapeup.horizon.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    horizon: Mapped[Horizon] = relationship(back_populates="pitches")
    bets: Mapped[list[Bet]] = relationship(back_populates="pitch")
    dependencies: Mapped[list[PitchDependency]] = relationship(
        back_populates="pitch",
        foreign_keys="PitchDependency.pitch_id",
    )


class PitchDependency(Base):
    """Pitch B depends on pitch A being DONE before B is recommended to bet/activate."""

    __tablename__ = "pitch_dependency"
    __table_args__ = (
        CheckConstraint(
            "pitch_id <> depends_on_pitch_id",
            name="ck_pitch_dependency_not_self",
        ),
        {"schema": "shapeup"},
    )

    pitch_id: Mapped[int] = mapped_column(
        ForeignKey("shapeup.pitch.id", ondelete="CASCADE"),
        primary_key=True,
    )
    depends_on_pitch_id: Mapped[int] = mapped_column(
        ForeignKey("shapeup.pitch.id", ondelete="CASCADE"),
        primary_key=True,
    )

    pitch: Mapped[Pitch] = relationship(
        back_populates="dependencies",
        foreign_keys=[pitch_id],
    )
    depends_on: Mapped[Pitch] = relationship(foreign_keys=[depends_on_pitch_id])


class Bet(Base):
    __tablename__ = "bet"
    __table_args__ = {"schema": "shapeup"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pitch_id: Mapped[int] = mapped_column(
        ForeignKey("shapeup.pitch.id", ondelete="CASCADE"),
        nullable=False,
    )
    cycle_id: Mapped[int] = mapped_column(
        ForeignKey("shapeup.cycle.id", ondelete="RESTRICT"),
        nullable=False,
    )
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    decision: Mapped[BetDecision] = mapped_column(
        Enum(BetDecision, name="bet_decision", schema="shapeup", native_enum=False),
        nullable=False,
    )
    circuit_breaker: Mapped[CircuitBreaker] = mapped_column(
        Enum(CircuitBreaker, name="circuit_breaker", schema="shapeup", native_enum=False),
        nullable=False,
        default=CircuitBreaker.IN_PROGRESS,
    )
    notes: Mapped[str | None] = mapped_column(Text)

    pitch: Mapped[Pitch] = relationship(back_populates="bets")
    cycle: Mapped[Cycle] = relationship(back_populates="bets")
    scopes: Mapped[list[Scope]] = relationship(back_populates="bet", order_by="Scope.sort_order")


class Scope(Base):
    __tablename__ = "scope"
    __table_args__ = {"schema": "shapeup"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bet_id: Mapped[int] = mapped_column(
        ForeignKey("shapeup.bet.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ScopeStatus] = mapped_column(
        Enum(ScopeStatus, name="scope_status", schema="shapeup", native_enum=False),
        nullable=False,
        default=ScopeStatus.UNSTARTED,
    )
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    bet: Mapped[Bet] = relationship(back_populates="scopes")
    hill_updates: Mapped[list[HillUpdate]] = relationship(
        back_populates="scope", order_by="HillUpdate.recorded_at"
    )


class HillUpdate(Base):
    __tablename__ = "hill_update"
    __table_args__ = (
        CheckConstraint(
            "position_pct IS NULL OR (position_pct >= 0 AND position_pct <= 100)",
            name="ck_hill_update_position_pct",
        ),
        {"schema": "shapeup"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    scope_id: Mapped[int] = mapped_column(
        ForeignKey("shapeup.scope.id", ondelete="CASCADE"),
        nullable=False,
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    phase: Mapped[HillPhase] = mapped_column(
        Enum(HillPhase, name="hill_phase", schema="shapeup", native_enum=False),
        nullable=False,
    )
    position_pct: Mapped[int | None] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text)

    scope: Mapped[Scope] = relationship(back_populates="hill_updates")


class DecisionLog(Base):
    __tablename__ = "decision_log"
    __table_args__ = {"schema": "shapeup"}

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    subject_type: Mapped[str] = mapped_column(String(64), nullable=False)
    subject_id: Mapped[int] = mapped_column(Integer, nullable=False)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    body_md: Mapped[str] = mapped_column(Text, nullable=False)
