"""ADR markdown document model for ``.circleai/adrs/<id>.md``."""

from pydantic import BaseModel, Field

from circleai.models.enums import AdrStatus


class AdrDocument(BaseModel):
    id: str
    status: AdrStatus
    title: str = ""
    context: str = ""
    decision: str = ""
    consequences: str = ""
    supersedes: str | None = None
    applies_to: list[str] = Field(default_factory=list)
