"""Approval gate model for ``.circleai/approvals/<id>.json``."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from circleai.models.enums import (
    Actor,
    ApprovalKind,
    ApprovalStatus,
    BetResolution,
    GateResolution,
)


class ApprovalDraft(BaseModel):
    """ADR draft payload stored on Approval until human approve."""

    title: str = ""
    context: str = ""
    decision: str = ""
    consequences: str = ""
    supersedes: str | None = None
    applies_to: list[str] = Field(default_factory=list)


class Approval(BaseModel):
    id: str
    kind: ApprovalKind
    status: ApprovalStatus
    target_pitch_id: str | None = None
    target_adr_id: str | None = None
    outcome: BetResolution | GateResolution | None = None
    draft: ApprovalDraft | dict[str, Any] | None = None
    proposed_at: datetime | None = None
    resolved_at: datetime | None = None
    proposer_actor: Actor | None = None
