from __future__ import annotations

from uuid import UUID


class IssuesError(Exception):
    """Base error for the issues service."""


class IssueNotFoundError(IssuesError):
    def __init__(self, issue_id: UUID) -> None:
        self.issue_id = issue_id
        super().__init__(f"Issue not found: {issue_id}")


class InvalidIssueTypeError(IssuesError):
    def __init__(self, type_code: str) -> None:
        self.type_code = type_code
        super().__init__(f"Invalid issue type: {type_code}")


class InvalidReporterActorError(IssuesError):
    def __init__(self, actor: str) -> None:
        self.actor = actor
        super().__init__(f"Invalid reporter actor: {actor}")


class InvalidTransitionError(IssuesError):
    def __init__(self, message: str) -> None:
        super().__init__(message)
