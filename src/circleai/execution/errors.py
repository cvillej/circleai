"""Execution guard errors (C08)."""


class ExecutionGuardError(ValueError):
    """Raised when an Execution transition guard fails."""


class EvidenceError(ValueError):
    """Raised when Policy A slice completion evidence is invalid or missing."""
