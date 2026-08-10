"""WorkOrder projection model (SDLC RepoPlan control)."""

from typing import Any

from pydantic import BaseModel, Field

from circleai.models.enums import DirtyReason, DirtyState, WorkOrderAction


class WorkOrder(BaseModel):
    revision: int
    dirty: DirtyState
    dirty_reason: DirtyReason | None = None
    action: WorkOrderAction
    args: dict[str, Any] = Field(default_factory=dict)
    rationale: str = ""
    pack: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    recovery: list[str] | None = None
