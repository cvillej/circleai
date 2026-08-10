"""Plan aggregate and nested machine-state models for ``.circleai/plan.json``."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from circleai.models.enums import (
    DirtyReason,
    DirtyState,
    DispatchState,
    PitchState,
    SliceState,
)


class BetMetadata(BaseModel):
    """Derived bet metadata when a pitch is active, shipped, or cut."""

    approved_at: datetime | None = None
    closed_at: datetime | None = None


class Pitch(BaseModel):
    state: PitchState
    queue_position: int
    problem: str = ""
    approach: str = ""
    rabbit_holes: str = ""
    no_gos: str = ""
    done_when: str = ""
    deps: list[str] = Field(default_factory=list)
    bet: BetMetadata | None = None


class DispatchControl(BaseModel):
    state: DispatchState = DispatchState.IDLE_NO_BET
    armed_slice_id: str | None = None


class SliceRecord(BaseModel):
    state: SliceState
    title: str
    done_when: str = ""
    path_hints: list[str] = Field(default_factory=list)
    backlog_position: int | None = None
    blocked_reason: str | None = None
    claimed_at: datetime | None = None
    holder: str | None = None
    evidence_sha: str | None = None


class SessionClaim(BaseModel):
    slice_id: str
    holder: str
    claimed_at: datetime
    expires_at: datetime


class Plan(BaseModel):
    dirty: DirtyState = DirtyState.CLEAN
    dirty_reason: DirtyReason | None = None
    pitch_queue: list[str] = Field(default_factory=list)
    pitches: dict[str, Pitch] = Field(default_factory=dict)
    dispatch: DispatchControl = Field(default_factory=DispatchControl)
    slices: dict[str, SliceRecord] = Field(default_factory=dict)
    backlog_order: list[str] = Field(default_factory=list)
    session_claim: SessionClaim | None = None
    approvals_index: list[str] = Field(default_factory=list)
    adrs_index: list[str] = Field(default_factory=list)
    recovery: dict[str, Any] | None = None
