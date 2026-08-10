"""Dispatch guard errors raised inside mutator callbacks."""


class DispatchGuardError(ValueError):
    """Raised when a Dispatch transition violates SDLC guards."""
