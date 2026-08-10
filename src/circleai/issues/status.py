from __future__ import annotations

import enum

from circleai.issues.models import Issue


class IssueStatus(str, enum.Enum):
    REQUESTED = "requested"
    ACCEPTED = "accepted"
    COMPLETED = "completed"


def derived_status(issue: Issue) -> IssueStatus:
    if issue.completed_at is not None:
        return IssueStatus.COMPLETED
    if issue.accepted_at is not None:
        return IssueStatus.ACCEPTED
    return IssueStatus.REQUESTED
