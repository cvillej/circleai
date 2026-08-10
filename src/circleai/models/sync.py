"""Agent-apply sync envelope types (S00 contract stubs)."""

from enum import StrEnum

from pydantic import BaseModel, Field


class ApplyMode(StrEnum):
    SOFT_DRAFT = "soft_draft"
    DURABLE_TRANSITION = "durable_transition"


class FileBundleEntry(BaseModel):
    path: str = Field(description="Repo-relative path under .circleai/")
    content: str = Field(description="Full UTF-8 file body")
    sha256: str = Field(description="sha256(content.encode('utf-8')).hexdigest()")
