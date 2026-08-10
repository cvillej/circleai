"""Head-eligible shaped pitch selection (SDLC pitch queue rules)."""

from __future__ import annotations

from circleai.betting.sync import active_pitch_id
from circleai.models.enums import PitchState
from circleai.models.plan import Pitch, Plan


def deps_shipped(plan: Plan, pitch: Pitch) -> bool:
    """Return True when every declared dependency is in ``shipped`` state."""
    for dep_id in pitch.deps:
        dep = plan.pitches.get(dep_id)
        if dep is None or dep.state != PitchState.SHIPPED:
            return False
    return True


def head_eligible_shaped_pitch_id(plan: Plan) -> str | None:
    """Earliest shaped pitch in queue with deps shipped; None if any pitch is active."""
    if active_pitch_id(plan) is not None:
        return None

    for pitch_id in plan.pitch_queue:
        pitch = plan.pitches.get(pitch_id)
        if pitch is None:
            continue
        if pitch.state != PitchState.SHAPED:
            continue
        if not deps_shipped(plan, pitch):
            continue
        return pitch_id
    return None
