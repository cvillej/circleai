"""Thin repository/service for CircleAI product releases (non-SOR)."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from circleai.releases.exceptions import ReleaseNotFoundError
from circleai.releases.models import Release, ReleaseStatus


class ReleaseService:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_version(self, version: str) -> Release:
        release = self._session.scalar(select(Release).where(Release.version == version))
        if release is None:
            raise ReleaseNotFoundError(version)
        return release

    def get_by_id(self, release_id: UUID) -> Release:
        release = self._session.get(Release, release_id)
        if release is None:
            msg = f"Release not found: {release_id}"
            raise ReleaseNotFoundError(msg)
        return release

    def resolve_version(self, version: str) -> Release:
        return self.get_by_version(version)

    def list_releases(self) -> list[Release]:
        stmt = select(Release).order_by(Release.created_at.desc(), Release.version.desc())
        return list(self._session.scalars(stmt))

    def plan(self, *, version: str, notes: str = "") -> Release:
        existing = self._session.scalar(select(Release).where(Release.version == version))
        if existing is not None:
            return existing
        release = Release(
            id=uuid4(),
            version=version,
            status=ReleaseStatus.PLANNED.value,
            notes=notes,
            created_at=datetime.now(tz=UTC),
        )
        self._session.add(release)
        self._session.flush()
        return release

    def record_cut(self, *, version: str, git_tag: str, notes: str = "") -> Release:
        release = self._session.scalar(select(Release).where(Release.version == version))
        now = datetime.now(tz=UTC)
        if release is None:
            release = Release(
                id=uuid4(),
                version=version,
                status=ReleaseStatus.CUT.value,
                git_tag=git_tag,
                cut_at=now,
                notes=notes,
                created_at=now,
            )
            self._session.add(release)
        else:
            release.status = ReleaseStatus.CUT.value
            release.git_tag = git_tag
            release.cut_at = now
            if notes:
                release.notes = notes
        self._session.flush()
        return release
