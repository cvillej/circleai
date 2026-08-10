"""Tests for Postgres release records and issue links."""

from __future__ import annotations

import pytest
from sqlalchemy.orm import Session

from circleai.issues.service import IssuesService
from circleai.issues.status import IssueStatus, derived_status
from circleai.releases.service import ReleaseService


@pytest.fixture
def release_service(db_session: Session) -> ReleaseService:
    return ReleaseService(db_session)


@pytest.fixture
def issues_service(db_session: Session) -> IssuesService:
    return IssuesService(db_session)


def test_release_plan_and_record_cut(release_service: ReleaseService) -> None:
    planned = release_service.plan(version="0.2.0", notes="next")
    assert planned.status == "planned"

    cut = release_service.record_cut(version="0.2.0", git_tag="v0.2.0")
    assert cut.status == "cut"
    assert cut.git_tag == "v0.2.0"
    assert cut.cut_at is not None


def test_issue_target_and_fixed_in_release(
    issues_service: IssuesService,
    release_service: ReleaseService,
) -> None:
    release_service.plan(version="0.3.0")

    issue = issues_service.create(
        type_code="bug",
        title="Mismatch warning",
        target_release="0.3.0",
    )
    assert issue.target_release is not None
    assert issue.target_release.version == "0.3.0"

    issues_service.accept(issue.id)
    release_service.record_cut(version="0.3.0", git_tag="v0.3.0")
    completed = issues_service.complete(issue.id, fixed_in_release="0.3.0")
    assert derived_status(completed) is IssueStatus.COMPLETED
    assert completed.fixed_in_release is not None
    assert completed.fixed_in_release.version == "0.3.0"


def test_issue_list_filters_by_release(
    issues_service: IssuesService,
    release_service: ReleaseService,
) -> None:
    release_service.plan(version="0.4.0")
    matched = issues_service.create(type_code="feature", title="A", target_release="0.4.0")
    issues_service.create(type_code="feature", title="B")

    results = issues_service.list(target_release="0.4.0")
    assert [item.id for item in results] == [matched.id]
