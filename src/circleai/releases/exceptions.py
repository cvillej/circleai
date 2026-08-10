"""Release service errors."""

from __future__ import annotations


class ReleasesError(Exception):
    """Base error for release service."""


class ReleaseNotFoundError(ReleasesError):
    def __init__(self, version: str) -> None:
        self.version = version
        super().__init__(f"Release not found: {version}")
