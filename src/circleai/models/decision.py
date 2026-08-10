"""Decision log entry model for ``.circleai/decisions/<utc>-<id>.md``."""

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class DecisionEntry(BaseModel):
    id: str
    event_type: str
    at: datetime
    body: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
