"""Parse git commit messages and close Shape Up scopes from trailers."""

from __future__ import annotations

import re
from dataclasses import dataclass

CLOSES_SCOPE_TRAILER = re.compile(
    r"^Closes-Scope:\s*(\d+)\s*$",
    re.MULTILINE | re.IGNORECASE,
)


@dataclass(frozen=True)
class CommitScopeCloseResult:
    scope_id: int
    scope_name: str
    closed: bool
    decision_id: int | None = None


def parse_closes_scope_ids(message: str) -> list[int]:
    """Return scope ids from Closes-Scope trailers, in order, deduplicated."""
    ids: list[int] = []
    seen: set[int] = set()
    for match in CLOSES_SCOPE_TRAILER.finditer(message):
        scope_id = int(match.group(1))
        if scope_id not in seen:
            seen.add(scope_id)
            ids.append(scope_id)
    return ids


def commit_subject(message: str) -> str:
    """First non-empty line of the commit message."""
    for line in message.splitlines():
        stripped = line.strip()
        if stripped:
            return stripped
    return "Scope closeout from commit."
