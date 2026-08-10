"""Pitch markdown document model for ``.circleai/pitches/<id>.md``."""

from pydantic import BaseModel, Field

from circleai.models.enums import PitchState


class PitchDocument(BaseModel):
    id: str
    state: PitchState
    queue_position: int
    deps: list[str] = Field(default_factory=list)
    problem: str = ""
    approach: str = ""
    rabbit_holes: str = ""
    no_gos: str = ""
    done_when: str = ""
