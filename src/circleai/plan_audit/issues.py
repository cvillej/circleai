"""End-state audit for Postgres supporting issues store (T09)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from circleai.issues.models import Issue, IssueType
from circleai.issues.service import VALID_ISSUE_TYPES
from circleai.issues.status import IssueStatus, derived_status
from circleai.plan_audit.errors import AuditReport, AuditViolation


class IssuesAuditor:
    """Audit ``circleai.issue`` rows for lifecycle and FK invariants.

    Status is derived from dates (``docs/circleai-sdlc.md`` issues section):
    ``completed_at`` → completed, else ``accepted_at`` → accepted, else requested.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def audit(self) -> AuditReport:
        """Run all issue checks; return aggregate violations."""
        issues = list(self._session.scalars(select(Issue).order_by(Issue.id)))
        violations: list[AuditViolation] = []
        for issue in issues:
            issue_id = str(issue.id)
            violations.extend(_check_date_order_valid(issue, issue_id))
            violations.extend(_check_status_derived_from_dates(issue, issue_id))
            violations.extend(_check_type_code_fk_valid(issue, issue_id, self._session))
        return AuditReport(violations=tuple(violations))

    def assert_clean(self) -> None:
        """Raise ``AssertionError`` when any issue invariant is violated."""
        self.audit().assert_clean()


def _check_date_order_valid(issue: Issue, issue_id: str) -> list[AuditViolation]:
    """``requested_at`` ≤ ``accepted_at`` ≤ ``completed_at`` when set."""
    violations: list[AuditViolation] = []
    path = f"issue.{issue_id}"

    if issue.accepted_at is not None and issue.accepted_at < issue.requested_at:
        violations.append(
            AuditViolation(
                check="date_order_valid",
                message=(
                    f"issue {issue_id}: accepted_at precedes requested_at"
                ),
                path=path,
            )
        )

    if issue.completed_at is not None:
        if issue.accepted_at is None:
            violations.append(
                AuditViolation(
                    check="date_order_valid",
                    message=(
                        f"issue {issue_id}: completed_at set without accepted_at"
                    ),
                    path=path,
                )
            )
        elif issue.completed_at < issue.accepted_at:
            violations.append(
                AuditViolation(
                    check="date_order_valid",
                    message=(
                        f"issue {issue_id}: completed_at precedes accepted_at"
                    ),
                    path=path,
                )
            )

    return violations


def _check_status_derived_from_dates(issue: Issue, issue_id: str) -> list[AuditViolation]:
    """Date nullability must align with ``derived_status`` priority."""
    violations: list[AuditViolation] = []
    path = f"issue.{issue_id}"
    status = derived_status(issue)

    if issue.completed_at is not None and status is not IssueStatus.COMPLETED:
        violations.append(
            AuditViolation(
                check="status_derived_from_dates",
                message=(
                    f"issue {issue_id}: completed_at set but derived status is "
                    f"{status.value}"
                ),
                path=path,
            )
        )

    if (
        issue.completed_at is None
        and issue.accepted_at is not None
        and status is not IssueStatus.ACCEPTED
    ):
        violations.append(
            AuditViolation(
                check="status_derived_from_dates",
                message=(
                    f"issue {issue_id}: accepted_at set without completed_at but "
                    f"derived status is {status.value}"
                ),
                path=path,
            )
        )

    if (
        issue.accepted_at is None
        and issue.completed_at is None
        and status is not IssueStatus.REQUESTED
    ):
        violations.append(
            AuditViolation(
                check="status_derived_from_dates",
                message=(
                    f"issue {issue_id}: no accept/complete dates but derived status "
                    f"is {status.value}"
                ),
                path=path,
            )
        )

    return violations


def _check_type_code_fk_valid(
    issue: Issue,
    issue_id: str,
    session: Session,
) -> list[AuditViolation]:
    """``type_code`` must be a seeded lookup value."""
    violations: list[AuditViolation] = []
    path = f"issue.{issue_id}.type_code"

    if issue.type_code not in VALID_ISSUE_TYPES:
        violations.append(
            AuditViolation(
                check="type_code_fk_valid",
                message=(
                    f"issue {issue_id}: type_code {issue.type_code!r} is not valid"
                ),
                path=path,
            )
        )
        return violations

    if session.get(IssueType, issue.type_code) is None:
        violations.append(
            AuditViolation(
                check="type_code_fk_valid",
                message=(
                    f"issue {issue_id}: type_code {issue.type_code!r} missing from "
                    "issue_type lookup"
                ),
                path=path,
            )
        )

    return violations
