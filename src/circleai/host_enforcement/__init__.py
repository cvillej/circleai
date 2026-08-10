"""Shared validation library and git hook entry (C13)."""

from circleai.host_enforcement.entry import main, run_validation
from circleai.host_enforcement.git_ctx import (
    find_git_toplevel,
    get_commit_files,
    get_commit_message,
    get_staged_files,
    read_commit_message_file,
)
from circleai.host_enforcement.hygiene import all_hygiene, is_hygiene_path, is_pure_circleai
from circleai.host_enforcement.policy import PolicyResult, validate_commit_policy

__all__ = [
    "PolicyResult",
    "all_hygiene",
    "find_git_toplevel",
    "get_commit_files",
    "get_commit_message",
    "get_staged_files",
    "is_hygiene_path",
    "is_pure_circleai",
    "main",
    "read_commit_message_file",
    "run_validation",
    "validate_commit_policy",
]
