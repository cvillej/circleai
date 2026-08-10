from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.issues.exceptions import (
    InvalidIssueTypeError,
    InvalidReporterActorError,
    InvalidTransitionError,
)
from circleai.issues.service import IssuesService
from circleai.issues.status import IssueStatus, derived_status


@pytest.fixture
def issues_service(db_session: Session) -> IssuesService:
    return IssuesService(db_session)


def test_create_issue_starts_requested(issues_service: IssuesService) -> None:
    issue = issues_service.create(
        type_code="bug",
        title="Login fails",
        description="500 on submit",
        reporter_actor="agent",
        reporter_session_id="sess-123",
    )

    assert derived_status(issue) is IssueStatus.REQUESTED
    assert issue.type_code == "bug"
    assert issue.title == "Login fails"
    assert issue.description == "500 on submit"
    assert issue.reporter_actor == "agent"
    assert issue.reporter_session_id == "sess-123"
    assert issue.accepted_at is None
    assert issue.completed_at is None


def test_accept_and_complete_lifecycle(issues_service: IssuesService) -> None:
    issue = issues_service.create(type_code="change", title="Rename setting")

    accepted = issues_service.accept(issue.id)
    assert derived_status(accepted) is IssueStatus.ACCEPTED
    assert accepted.accepted_at is not None

    completed = issues_service.complete(issue.id)
    assert derived_status(completed) is IssueStatus.COMPLETED
    assert completed.completed_at is not None


def test_complete_without_accept_rejected(issues_service: IssuesService) -> None:
    issue = issues_service.create(type_code="feature", title="Dark mode")

    with pytest.raises(InvalidTransitionError, match="accepted"):
        issues_service.complete(issue.id)


def test_accept_when_already_accepted_rejected(issues_service: IssuesService) -> None:
    issue = issues_service.create(type_code="bug", title="Crash")
    issues_service.accept(issue.id)

    with pytest.raises(InvalidTransitionError, match="requested"):
        issues_service.accept(issue.id)


def test_complete_when_already_completed_rejected(issues_service: IssuesService) -> None:
    issue = issues_service.create(type_code="bug", title="Crash")
    issues_service.accept(issue.id)
    issues_service.complete(issue.id)

    with pytest.raises(InvalidTransitionError, match="accepted"):
        issues_service.complete(issue.id)


def test_invalid_type_rejected(issues_service: IssuesService) -> None:
    with pytest.raises(InvalidIssueTypeError):
        issues_service.create(type_code="hotfix", title="Bad type")


def test_invalid_reporter_actor_rejected(issues_service: IssuesService) -> None:
    with pytest.raises(InvalidReporterActorError):
        issues_service.create(
            type_code="bug",
            title="Bad actor",
            reporter_actor="bot",
        )


def test_list_filters_by_type_and_status(issues_service: IssuesService) -> None:
    bug = issues_service.create(type_code="bug", title="Bug")
    change = issues_service.create(type_code="change", title="Change")
    issues_service.accept(change.id)

    requested_bugs = issues_service.list(type_code="bug", status=IssueStatus.REQUESTED)
    accepted_changes = issues_service.list(type_code="change", status=IssueStatus.ACCEPTED)

    assert [item.id for item in requested_bugs] == [bug.id]
    assert [item.id for item in accepted_changes] == [change.id]


def test_service_rejects_backdated_accept(issues_service: IssuesService) -> None:
    requested_at = datetime(2026, 8, 10, 12, 0, tzinfo=UTC)
    issue = issues_service.create(
        type_code="bug",
        title="Backdated accept",
        requested_at=requested_at,
    )

    with pytest.raises(InvalidTransitionError, match="accepted_at"):
        issues_service.accept(
            issue.id,
            accepted_at=requested_at - timedelta(minutes=1),
        )


def test_service_rejects_backdated_complete(issues_service: IssuesService) -> None:
    requested_at = datetime(2026, 8, 10, 12, 0, tzinfo=UTC)
    accepted_at = datetime(2026, 8, 10, 13, 0, tzinfo=UTC)
    issue = issues_service.create(
        type_code="bug",
        title="Backdated complete",
        requested_at=requested_at,
    )
    issues_service.accept(issue.id, accepted_at=accepted_at)

    with pytest.raises(InvalidTransitionError, match="completed_at"):
        issues_service.complete(
            issue.id,
            completed_at=accepted_at - timedelta(minutes=1),
        )


def test_issues_do_not_write_circleai_sor(
    issues_service: IssuesService,
    temp_git_repo: Path,
) -> None:
    issues_service.create(type_code="bug", title="No SOR writes")

    circleai_dir = temp_git_repo / ".circleai"
    assert not circleai_dir.exists()
