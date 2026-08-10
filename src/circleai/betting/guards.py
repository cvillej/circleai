"""Pitch machine guard checks (SDLC § Pitch machine, patch rules)."""

from __future__ import annotations

from circleai.betting.errors import BettingGuardError
from circleai.models.enums import DispatchState, PitchState
from circleai.models.plan import Pitch, Plan

SHAPED_REQUIRED_FIELDS: tuple[str, ...] = (
    "problem",
    "approach",
    "rabbit_holes",
    "no_gos",
    "done_when",
)

PATCHABLE_FIELDS: frozenset[str] = frozenset(SHAPED_REQUIRED_FIELDS) | {"deps"}


def missing_shaped_fields(pitch: Pitch) -> list[str]:
    """Return required shaped field names that are empty."""
    return [name for name in SHAPED_REQUIRED_FIELDS if not getattr(pitch, name).strip()]


def validate_shaped_fields(pitch: Pitch) -> None:
    """Raise when required shaped fields are missing."""
    missing = missing_shaped_fields(pitch)
    if missing:
        msg = f"missing required shaped fields: {', '.join(missing)}"
        raise BettingGuardError(msg)


def is_no_go_widen(old: str, new: str) -> bool:
    """Return True when ``new`` removes restrictions present in ``old``."""
    old_lines = {line.strip() for line in old.splitlines() if line.strip()}
    new_lines = {line.strip() for line in new.splitlines() if line.strip()}
    if not old_lines:
        return False
    return not old_lines.issubset(new_lines)


def validate_patch_field(pitch: Pitch, *, field: str, new_value: str) -> None:
    """Apply SDLC patch rules for a single field update."""
    if field not in PATCHABLE_FIELDS:
        msg = f"unknown pitch field: {field}"
        raise BettingGuardError(msg)

    if pitch.state in (PitchState.SHIPPED, PitchState.CUT):
        msg = f"cannot patch pitch in terminal state {pitch.state.value}"
        raise BettingGuardError(msg)

    if pitch.state in (PitchState.INTENT, PitchState.SHAPED):
        return

    if pitch.state == PitchState.ACTIVE:
        if field in {"approach", "done_when"}:
            msg = f"{field} on active pitch requires replan_bet"
            raise BettingGuardError(msg)
        if field == "no_gos" and is_no_go_widen(pitch.no_gos, new_value):
            msg = "widening no-gos on active pitch requires replan_bet or consent"
            raise BettingGuardError(msg)
        return

    msg = f"cannot patch pitch in state {pitch.state.value}"
    raise BettingGuardError(msg)


def reject_silent_abandon(pitch: Pitch, *, new_state: PitchState | None = None) -> None:
    """Reject transitions that would silently abandon an active bet."""
    if pitch.state == PitchState.ACTIVE and new_state is not None and new_state != PitchState.ACTIVE:
        msg = "cannot silently abandon active pitch; use ship/cut via Approval"
        raise BettingGuardError(msg)


def reject_non_intent_mark_shaped(pitch: Pitch) -> None:
    """``pitch_mark_shaped`` is only valid from intent."""
    if pitch.state != PitchState.INTENT:
        msg = f"pitch_mark_shaped requires intent state; got {pitch.state.value}"
        raise BettingGuardError(msg)


def reject_replan_non_active(pitch: Pitch) -> None:
    """``replan_bet`` is only valid on active pitches."""
    if pitch.state != PitchState.ACTIVE:
        msg = f"replan_bet requires active pitch; got {pitch.state.value}"
        raise BettingGuardError(msg)


def assert_dispatch_idle_no_bet(plan: Plan) -> None:
    """Becoming shaped must not arm dispatch or create a bet."""
    if plan.dispatch.state != DispatchState.IDLE_NO_BET:
        msg = (
            "pitch_mark_shaped requires dispatch idle_no_bet; "
            f"got {plan.dispatch.state.value}"
        )
        raise BettingGuardError(msg)
