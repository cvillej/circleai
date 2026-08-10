"""GitSorAdapter — load ``.circleai/`` via real git (C02); writes in legacy (S11)."""

from circleai.git_sor import legacy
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
    "legacy",
]
