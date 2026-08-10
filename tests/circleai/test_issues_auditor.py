"""Unit tests for IssuesAuditor Postgres invariant checks (T09)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from sqlalchemy.orm import Session

from circleai.issues.models import Issue
from circleai.issues.service import IssuesService
from circleai.plan_audit import IssuesAuditor
from circleai.plan_audit.issues import (
    _check_date_order_valid,
    _check_type_code_fk_valid,
)


@pytest.fixture
def issues_service(db_session: Session) -> IssuesService:
    return IssuesService(db_session)


def test_empty_issues_table_is_clean(db_session: Session) -> None:
    report = IssuesAuditor(db_session).audit()
    assert report.ok
    IssuesAuditor(db_session).assert_clean()


def test_completed_lifecycle_is_clean(
    issues_service: IssuesService,
    db_session: Session,
) -> None:
    issue = issues_service.create(type_code="bug", title="Lifecycle")
    issues_service.accept(issue.id)
    issues_service.complete(issue.id)
    db_session.commit()

    report = IssuesAuditor(db_session).audit()
    assert report.ok
    IssuesAuditor(db_session).assert_clean()


def test_requested_issue_is_clean(
    issues_service: IssuesService,
    db_session: Session,
) -> None:
    issues_service.create(type_code="feature", title="Requested only")
    db_session.commit()

    report = IssuesAuditor(db_session).audit()
    assert report.ok


def test_completed_without_accept_fails_date_order() -> None:
    requested_at = datetime(2026, 8, 10, 12, 0, tzinfo=UTC)
    issue = Issue(
        id=uuid4(),
        type_code="bug",
        title="Bad complete",
        description="",
        requested_at=requested_at,
        completed_at=requested_at + timedelta(hours=1),
    )

    violations = _check_date_order_valid(issue, str(issue.id))
    assert violations
    assert violations[0].check == "date_order_valid"


def test_inverted_accept_and_complete_dates_fail() -> None:
    requested_at = datetime(2026, 8, 10, 12, 0, tzinfo=UTC)
    issue = Issue(
        id=uuid4(),
        type_code="change",
        title="Inverted dates",
        description="",
        requested_at=requested_at,
        accepted_at=requested_at + timedelta(hours=2),
        completed_at=requested_at + timedelta(hours=1),
    )

    violations = _check_date_order_valid(issue, str(issue.id))
    assert violations
    assert violations[0].check == "date_order_valid"


def test_invalid_type_code_fails() -> None:
    issue = MagicMock(spec=Issue)
    issue.type_code = "hotfix"
    session = MagicMock()

    violations = _check_type_code_fk_valid(issue, "issue-1", session)
    assert len(violations) == 1
    assert violations[0].check == "type_code_fk_valid"
    session.get.assert_not_called()


def test_orphan_type_code_missing_lookup_fails() -> None:
    issue = MagicMock(spec=Issue)
    issue.type_code = "bug"
    session = MagicMock()
    session.get.return_value = None

    violations = _check_type_code_fk_valid(issue, "issue-1", session)
    assert len(violations) == 1
    assert violations[0].check == "type_code_fk_valid"
