"""Betting guard errors raised inside mutator callbacks."""


class BettingGuardError(ValueError):
    """Raised when a pitch transition or patch violates SDLC guards."""
