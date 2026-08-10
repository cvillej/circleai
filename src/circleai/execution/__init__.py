"""Slice backlog, SessionClaim, start/complete/fail_fast (C08)."""

from circleai.execution.errors import EvidenceError, ExecutionGuardError
from circleai.execution.evidence import EvidenceResult, suggested_trailer, verify_slice_evidence
from circleai.execution.leftovers import (
    apply_cut_leftovers,
    apply_ship_leftovers,
    supersede_unfinished_slices,
)
from circleai.execution.service import (
    AbandonOutcome,
    SplitChild,
    SliceDef,
    backlog_upsert,
    complete_slice,
    fail_fast,
    start_slice,
    unblock,
)

__all__ = [
    "AbandonOutcome",
    "EvidenceError",
    "EvidenceResult",
    "ExecutionGuardError",
    "SliceDef",
    "SplitChild",
    "apply_cut_leftovers",
    "apply_ship_leftovers",
    "backlog_upsert",
    "complete_slice",
    "fail_fast",
    "start_slice",
    "suggested_trailer",
    "supersede_unfinished_slices",
    "unblock",
    "verify_slice_evidence",
]
