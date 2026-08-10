"""Dispatch control machine and arm_dispatch (C07)."""

from circleai.dispatch.guards import (
    assert_start_requires_arm,
    open_slices_in_backlog,
    start_slice_armed,
)
from circleai.dispatch.service import (
    EmptyBacklogJudgment,
    after_complete_or_release,
    arm_dispatch,
    project_empty_backlog,
)

__all__ = [
    "EmptyBacklogJudgment",
    "after_complete_or_release",
    "arm_dispatch",
    "assert_start_requires_arm",
    "open_slices_in_backlog",
    "project_empty_backlog",
    "start_slice_armed",
]
