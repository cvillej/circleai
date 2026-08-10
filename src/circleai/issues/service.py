from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from circleai.issues.exceptions import (
    InvalidIssueTypeError,
    InvalidReporterActorError,
    InvalidTransitionError,
    IssueNotFoundError,
)
from circleai.issues.models import Issue, IssueType
from circleai.issues.status import IssueStatus, derived_status
from circleai.releases.exceptions import ReleaseNotFoundError
from circleai.releases.service import ReleaseService

VALID_ISSUE_TYPES = frozenset({"bug", "change", "feature"})
VALID_REPORTER_ACTORS = frozenset({"agent", "human"})


class IssuesService:
    """Thin repository/service for CircleAI supporting issues (non-SOR)."""

    def __init__(self, session: Session) -> None:
        self._session = session
        self._releases = ReleaseService(session)

    @staticmethod
    def derived_status(issue: Issue) -> IssueStatus:
        return derived_status(issue)

    def create(
        self,
        *,
        type_code: str,
        title: str,
        description: str = "",
        reporter_actor: str | None = None,
        reporter_session_id: str | None = None,
        requested_at: datetime | None = None,
        target_release: str | None = None,
    ) -> Issue:
        self._validate_type_code(type_code)
        if reporter_actor is not None:
            self._validate_reporter_actor(reporter_actor)

        target_release_id = None
        if target_release is not None:
            target_release_id = self._resolve_or_plan_release_id(target_release)

        issue = Issue(
            id=uuid4(),
            type_code=type_code,
            title=title,
            description=description,
            requested_at=requested_at or datetime.now(tz=UTC),
            reporter_actor=reporter_actor,
            reporter_session_id=reporter_session_id,
            target_release_id=target_release_id,
        )
        self._session.add(issue)
        self._session.flush()
        return issue

    def get(self, issue_id: UUID) -> Issue:
        issue = self._session.get(Issue, issue_id)
        if issue is None:
            raise IssueNotFoundError(issue_id)
        return issue

    def list(
        self,
        *,
        type_code: str | None = None,
        status: IssueStatus | None = None,
        target_release: str | None = None,
        fixed_in_release: str | None = None,
    ) -> list[Issue]:
        stmt = select(Issue).order_by(Issue.requested_at.desc(), Issue.id)
        if type_code is not None:
            self._validate_type_code(type_code)
            stmt = stmt.where(Issue.type_code == type_code)
        if status is not None:
            stmt = stmt.where(self._status_predicate(status))
        if target_release is not None:
            release = self._releases.resolve_version(target_release)
            stmt = stmt.where(Issue.target_release_id == release.id)
        if fixed_in_release is not None:
            release = self._releases.resolve_version(fixed_in_release)
            stmt = stmt.where(Issue.fixed_in_release_id == release.id)

        return list(self._session.scalars(stmt))

    def accept(self, issue_id: UUID, *, accepted_at: datetime | None = None) -> Issue:
        issue = self.get(issue_id)
        if derived_status(issue) is not IssueStatus.REQUESTED:
            raise InvalidTransitionError(
                "Issue must be in requested status before it can be accepted."
            )

        next_accepted_at = accepted_at or datetime.now(tz=UTC)
        if next_accepted_at < issue.requested_at:
            raise InvalidTransitionError("accepted_at must be greater than or equal to requested_at.")

        issue.accepted_at = next_accepted_at
        self._session.flush()
        return issue

    def complete(
        self,
        issue_id: UUID,
        *,
        completed_at: datetime | None = None,
        fixed_in_release: str | None = None,
    ) -> Issue:
        issue = self.get(issue_id)
        if derived_status(issue) is not IssueStatus.ACCEPTED:
            raise InvalidTransitionError(
                "Issue must be accepted before it can be completed."
            )

        next_completed_at = completed_at or datetime.now(tz=UTC)
        if issue.accepted_at is None or next_completed_at < issue.accepted_at:
            raise InvalidTransitionError(
                "completed_at must be greater than or equal to accepted_at."
            )

        if fixed_in_release is not None:
            issue.fixed_in_release_id = self._resolve_or_plan_release_id(fixed_in_release)

        issue.completed_at = next_completed_at
        self._session.flush()
        return issue

    def _resolve_or_plan_release_id(self, version: str) -> UUID:
        try:
            return self._releases.resolve_version(version).id
        except ReleaseNotFoundError:
            return self._releases.plan(version=version).id

    def _validate_type_code(self, type_code: str) -> None:
        if type_code not in VALID_ISSUE_TYPES:
            raise InvalidIssueTypeError(type_code)

        exists = self._session.get(IssueType, type_code)
        if exists is None:
            raise InvalidIssueTypeError(type_code)

    @staticmethod
    def _validate_reporter_actor(actor: str) -> None:
        if actor not in VALID_REPORTER_ACTORS:
            raise InvalidReporterActorError(actor)

    @staticmethod
    def _status_predicate(status: IssueStatus):
        if status is IssueStatus.REQUESTED:
            return Issue.accepted_at.is_(None) & Issue.completed_at.is_(None)
        if status is IssueStatus.ACCEPTED:
            return Issue.accepted_at.is_not(None) & Issue.completed_at.is_(None)
        if status is IssueStatus.COMPLETED:
            return Issue.completed_at.is_not(None)
        msg = f"Unsupported issue status filter: {status}"
        raise ValueError(msg)
