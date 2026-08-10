"""Structured success and rejection envelopes (SDLC Implementation contract)."""

from typing import Literal

from pydantic import BaseModel

from circleai.models.enums import Actor, DirtyReason, DirtyState, RejectionCode
from circleai.models.sync import ApplyMode, FileBundleEntry
from circleai.models.work_order import WorkOrder


class SuccessEnvelope(BaseModel):
    ok: Literal[True] = True
    revision: int
    dirty: DirtyState
    dirty_reason: DirtyReason | None = None
    work_order: WorkOrder | None = None
    file_bundle: list[FileBundleEntry] | None = None
    bundle_hash: str | None = None
    apply_mode: ApplyMode | None = None
    pending_apply: bool = False
    commit_reminder: str | None = None
    suggested_commit_message: str | None = None


class RejectionEnvelope(BaseModel):
    ok: Literal[False] = False
    code: RejectionCode
    message: str
    actor: Actor | None = None
    revision: int | None = None
    dirty: DirtyState | None = None
    dirty_reason: DirtyReason | None = None
    work_order: WorkOrder | None = None
