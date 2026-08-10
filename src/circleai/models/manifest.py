"""Manifest model for ``.circleai/manifest.json``."""

from pydantic import BaseModel, Field


class ManifestIndexes(BaseModel):
    pitch_ids: list[str] = Field(default_factory=list)
    approval_ids: list[str] = Field(default_factory=list)
    adr_ids: list[str] = Field(default_factory=list)
    decision_ids: list[str] = Field(default_factory=list)


class Manifest(BaseModel):
    revision: int
    last_sor_sha: str | None = None
    content_hashes: dict[str, str] = Field(default_factory=dict)
    indexes: ManifestIndexes = Field(default_factory=ManifestIndexes)
