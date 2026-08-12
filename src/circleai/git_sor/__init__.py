"""GitSorAdapter — load ``.circleai/`` via real git (read/verify only in production)."""

from circleai.git_sor.adapter import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.errors import GitSorError, MergeConflictDetected, NotAGitRepo, SorCommitError

__all__ = [
    "GitSorAdapter",
    "GitSorError",
    "MergeConflictDetected",
    "NotAGitRepo",
    "RepoPlanBundle",
    "SorCommitError",
]
