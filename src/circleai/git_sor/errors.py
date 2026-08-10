"""GitSorAdapter error types."""


class GitSorError(Exception):
    """Base error for git SOR adapter failures."""


class NotAGitRepo(GitSorError):
    """Raised when the configured path is not inside a git repository."""


class MergeConflictDetected(GitSorError):
    """Raised when merge conflict markers are present under ``.circleai/``."""


class SorCommitError(GitSorError):
    """Raised when a SOR git commit fails."""

    def __init__(self, message: str, *, stderr: str = "") -> None:
        super().__init__(message)
        self.stderr = stderr
