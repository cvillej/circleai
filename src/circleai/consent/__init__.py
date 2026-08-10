"""Approval propose/resolve machine (C06)."""

from circleai.consent.guards import (
    blocking_approval_ids,
    has_blocking_approval,
    is_blocking_kind,
)
from circleai.consent.service import propose_gate, resolve_gate

__all__ = [
    "blocking_approval_ids",
    "has_blocking_approval",
    "is_blocking_kind",
    "propose_gate",
    "resolve_gate",
]
