"""Dual-write sync helpers for pitch queue and markdown documents."""

from __future__ import annotations

from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.enums import PitchState
from circleai.models.pitch_doc import PitchDocument
from circleai.models.plan import Pitch, Plan


def pitch_to_document(pitch_id: str, pitch: Pitch) -> PitchDocument:
    """Build a ``PitchDocument`` mirror for SOR markdown persistence."""
    return PitchDocument(
        id=pitch_id,
        state=pitch.state,
        queue_position=pitch.queue_position,
        deps=list(pitch.deps),
        problem=pitch.problem,
        approach=pitch.approach,
        rabbit_holes=pitch.rabbit_holes,
        no_gos=pitch.no_gos,
        done_when=pitch.done_when,
    )


def sync_pitch_to_bundle(bundle: RepoPlanBundle, pitch_id: str, pitch: Pitch) -> None:
    """Dual-write a pitch into ``plan.pitches`` and ``bundle.pitches``."""
    bundle.plan.pitches[pitch_id] = pitch
    bundle.pitches[pitch_id] = pitch_to_document(pitch_id, pitch)


def active_pitch_id(plan: Plan) -> str | None:
    """Return the id of the active pitch, if any."""
    for pitch_id, pitch in plan.pitches.items():
        if pitch.state == PitchState.ACTIVE:
            return pitch_id
    return None


def assert_at_most_one_active(plan: Plan) -> None:
    """Raise if more than one pitch is active."""
    active_ids = [
        pitch_id
        for pitch_id, pitch in plan.pitches.items()
        if pitch.state == PitchState.ACTIVE
    ]
    if len(active_ids) > 1:
        msg = f"at most one pitch may be active; found {active_ids}"
        raise ValueError(msg)


def rewrite_pitch_queue(bundle: RepoPlanBundle, ordered_ids: list[str]) -> None:
    """Rewrite ``pitch_queue`` and mirror ``queue_position`` on each pitch."""
    plan = bundle.plan
    unknown = [pitch_id for pitch_id in ordered_ids if pitch_id not in plan.pitches]
    if unknown:
        msg = f"unknown pitch ids in reorder: {', '.join(unknown)}"
        raise ValueError(msg)

    plan.pitch_queue = list(ordered_ids)
    for position, pitch_id in enumerate(ordered_ids):
        pitch = plan.pitches[pitch_id]
        pitch.queue_position = position
        if pitch_id in bundle.pitches:
            bundle.pitches[pitch_id].queue_position = position


def insert_pitch_at_position(
    bundle: RepoPlanBundle,
    pitch_id: str,
    *,
    position: int,
) -> None:
    """Insert ``pitch_id`` into ``pitch_queue`` at ``position`` and renumber."""
    queue = list(bundle.plan.pitch_queue)
    if pitch_id in queue:
        queue.remove(pitch_id)
    if position < 0 or position > len(queue):
        msg = f"queue position {position} out of range for queue length {len(queue)}"
        raise ValueError(msg)
    queue.insert(position, pitch_id)
    rewrite_pitch_queue(bundle, queue)
