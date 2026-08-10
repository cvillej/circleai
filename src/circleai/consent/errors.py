"""Consent guard errors raised inside mutator callbacks."""


class ConsentGuardError(ValueError):
    """Raised when an Approval transition violates SDLC guards."""
