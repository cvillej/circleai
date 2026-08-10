"""Empty RepoPlan factory (revision 0 / initial clean state)."""

from circleai.models.enums import DirtyState, DispatchState
from circleai.models.manifest import Manifest
from circleai.models.plan import DispatchControl, Plan


def empty_repo_plan() -> tuple[Manifest, Plan]:
    """Return initial clean RepoPlan with revision 0 and no pitches or slices."""
    manifest = Manifest(revision=0, last_sor_sha=None)
    plan = Plan(
        dirty=DirtyState.CLEAN,
        dirty_reason=None,
        pitch_queue=[],
        pitches={},
        dispatch=DispatchControl(state=DispatchState.IDLE_NO_BET, armed_slice_id=None),
        slices={},
        backlog_order=[],
        session_claim=None,
        approvals_index=[],
        adrs_index=[],
    )
    return manifest, plan
