"""End-state RepoPlan invariant auditor over git SOR (T01)."""

from __future__ import annotations

from pathlib import Path

from circleai.betting.sync import active_pitch_id, assert_at_most_one_active
from circleai.consent.guards import blocking_approval_ids
from circleai.dispatch.guards import open_slices_in_backlog
from circleai.execution.guards import assert_at_most_one_claimed
from circleai.git_sor.adapter import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.errors import MergeConflictDetected
from circleai.git_sor.paths import circleai_root, manifest_path, plan_path
from circleai.models.enums import (
    ApprovalKind,
    DirtyState,
    DispatchState,
    PitchState,
    SliceState,
)
from circleai.models.serde import load_manifest, load_plan
from circleai.plan_audit.errors import AuditReport, AuditViolation

_EMPTY_BACKLOG_STATES: frozenset[DispatchState] = frozenset(
    {
        DispatchState.EMPTY_BACKLOG_FILL_GAP,
        DispatchState.EMPTY_BACKLOG_READY_TO_SHIP,
        DispatchState.EMPTY_BACKLOG_NEEDS_REPLAN,
    }
)

_ACTIVE_DISPATCH_STATES: frozenset[DispatchState] = frozenset(
    {
        DispatchState.AWAIT_DISPATCH,
        DispatchState.DISPATCH_ARMED,
        DispatchState.SESSION_ACTIVE,
        DispatchState.EMPTY_BACKLOG_FILL_GAP,
        DispatchState.EMPTY_BACKLOG_READY_TO_SHIP,
        DispatchState.EMPTY_BACKLOG_NEEDS_REPLAN,
    }
)


class PlanAuditor:
    """Load ``.circleai/`` and assert global RepoPlan invariants from the SDLC."""

    def __init__(self, repo_root: Path) -> None:
        self._repo_root = repo_root

    def audit(self) -> AuditReport:
        """Run all invariant checks; return aggregate violations."""
        bundle = _load_bundle(self._repo_root)
        checks = (
            _check_at_most_one_active_pitch,
            _check_at_most_one_claim,
            _check_dispatch_consistent,
            _check_backlog_order_valid,
            _check_slice_states_valid,
            _check_approval_files_match_index,
            _check_pitch_queue_consistent,
            _check_dirty_recovery_state,
            _check_revision_non_negative,
            _check_no_orphan_pending_blocking,
        )
        violations: list[AuditViolation] = []
        for check in checks:
            violations.extend(check(bundle))
        return AuditReport(violations=tuple(violations))

    def assert_clean(self) -> None:
        """Raise ``AssertionError`` when any invariant is violated."""
        self.audit().assert_clean()


def _load_bundle(repo_root: Path) -> RepoPlanBundle:
    """Load SOR for audit; tolerate merge conflict markers on non-core files."""
    adapter = GitSorAdapter(repo_root)
    circleai = circleai_root(repo_root)
    if not circleai.is_dir():
        return RepoPlanBundle.empty()

    try:
        return adapter.load()
    except MergeConflictDetected:
        manifest_file = manifest_path(repo_root)
        plan_file = plan_path(repo_root)
        if not manifest_file.is_file() or not plan_file.is_file():
            return RepoPlanBundle.empty()
        manifest = load_manifest(manifest_file.read_text(encoding="utf-8"))
        plan = load_plan(plan_file.read_text(encoding="utf-8"))
        return RepoPlanBundle(manifest=manifest, plan=plan)


def _check_at_most_one_active_pitch(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC Pitch machine — at most one pitch in ``active`` state."""
    try:
        assert_at_most_one_active(bundle.plan)
    except ValueError as exc:
        return [
            AuditViolation(
                check="at_most_one_active_pitch",
                message=str(exc),
                path="plan.pitches",
            )
        ]
    return []


def _check_at_most_one_claim(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC Slice / SessionClaim — at most one claimed slice repo-wide (v1 serial)."""
    violations: list[AuditViolation] = []
    try:
        assert_at_most_one_claimed(bundle.plan)
    except Exception as exc:
        violations.append(
            AuditViolation(
                check="at_most_one_claim",
                message=str(exc),
                path="plan.slices",
            )
        )

    claim = bundle.plan.session_claim
    if claim is not None:
        record = bundle.plan.slices.get(claim.slice_id)
        if record is None:
            violations.append(
                AuditViolation(
                    check="at_most_one_claim",
                    message=f"session_claim references unknown slice {claim.slice_id}",
                    path="plan.session_claim",
                )
            )
    return violations


def _check_dispatch_consistent(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC Dispatch control machine — pacing substate matches active pitch and claim."""
    plan = bundle.plan
    dispatch = plan.dispatch
    active_id = active_pitch_id(plan)
    violations: list[AuditViolation] = []

    if dispatch.state == DispatchState.IDLE_NO_BET:
        if active_id is not None:
            violations.append(
                AuditViolation(
                    check="dispatch_consistent",
                    message=(
                        f"dispatch is idle_no_bet but pitch {active_id} is active"
                    ),
                    path="plan.dispatch.state",
                )
            )
        if plan.session_claim is not None:
            violations.append(
                AuditViolation(
                    check="dispatch_consistent",
                    message="dispatch is idle_no_bet but a session claim exists",
                    path="plan.session_claim",
                )
            )
        if dispatch.armed_slice_id is not None:
            violations.append(
                AuditViolation(
                    check="dispatch_consistent",
                    message=(
                        f"dispatch is idle_no_bet but armed_slice_id is "
                        f"{dispatch.armed_slice_id}"
                    ),
                    path="plan.dispatch.armed_slice_id",
                )
            )
        return violations

    if active_id is None:
        violations.append(
            AuditViolation(
                check="dispatch_consistent",
                message=(
                    f"dispatch is {dispatch.state.value} but no pitch is active"
                ),
                path="plan.dispatch.state",
            )
        )
        return violations

    if dispatch.state not in _ACTIVE_DISPATCH_STATES:
        violations.append(
            AuditViolation(
                check="dispatch_consistent",
                message=f"unknown dispatch state {dispatch.state.value}",
                path="plan.dispatch.state",
            )
        )

    if dispatch.state == DispatchState.SESSION_ACTIVE:
        claim = plan.session_claim
        if claim is None:
            violations.append(
                AuditViolation(
                    check="dispatch_consistent",
                    message="dispatch is session_active but no session claim exists",
                    path="plan.session_claim",
                )
            )
        else:
            record = plan.slices.get(claim.slice_id)
            if record is None or record.state != SliceState.CLAIMED:
                state = record.state.value if record else "missing"
                violations.append(
                    AuditViolation(
                        check="dispatch_consistent",
                        message=(
                            f"session_active claim slice {claim.slice_id} "
                            f"must be claimed; got {state}"
                        ),
                        path=f"plan.slices.{claim.slice_id}.state",
                    )
                )

    if dispatch.state == DispatchState.DISPATCH_ARMED:
        if plan.session_claim is not None:
            violations.append(
                AuditViolation(
                    check="dispatch_consistent",
                    message="dispatch is dispatch_armed but a session claim exists",
                    path="plan.session_claim",
                )
            )
        armed_id = dispatch.armed_slice_id
        if armed_id is None:
            violations.append(
                AuditViolation(
                    check="dispatch_consistent",
                    message="dispatch is dispatch_armed but armed_slice_id is unset",
                    path="plan.dispatch.armed_slice_id",
                )
            )
        else:
            record = plan.slices.get(armed_id)
            if record is None:
                violations.append(
                    AuditViolation(
                        check="dispatch_consistent",
                        message=f"armed slice {armed_id} does not exist",
                        path="plan.dispatch.armed_slice_id",
                    )
                )
            elif record.state != SliceState.OPEN:
                violations.append(
                    AuditViolation(
                        check="dispatch_consistent",
                        message=(
                            f"armed slice {armed_id} must be open; "
                            f"got {record.state.value}"
                        ),
                        path=f"plan.slices.{armed_id}.state",
                    )
                )

    if dispatch.state in _EMPTY_BACKLOG_STATES and open_slices_in_backlog(plan):
        violations.append(
            AuditViolation(
                check="dispatch_consistent",
                message=(
                    f"dispatch is {dispatch.state.value} but backlog has open slices"
                ),
                path="plan.backlog_order",
            )
        )

    if dispatch.state == DispatchState.AWAIT_DISPATCH and dispatch.armed_slice_id is not None:
        violations.append(
            AuditViolation(
                check="dispatch_consistent",
                message="dispatch is await_dispatch but armed_slice_id is set",
                path="plan.dispatch.armed_slice_id",
            )
        )

    return violations


def _check_backlog_order_valid(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC entity model — backlog_order ids exist in slices; no duplicates."""
    plan = bundle.plan
    violations: list[AuditViolation] = []
    seen: set[str] = set()

    for slice_id in plan.backlog_order:
        if slice_id in seen:
            violations.append(
                AuditViolation(
                    check="backlog_order_valid",
                    message=f"duplicate slice id in backlog_order: {slice_id}",
                    path="plan.backlog_order",
                )
            )
        seen.add(slice_id)
        if slice_id not in plan.slices:
            violations.append(
                AuditViolation(
                    check="backlog_order_valid",
                    message=f"backlog_order references unknown slice: {slice_id}",
                    path="plan.backlog_order",
                )
            )

    return violations


def _check_slice_states_valid(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC Slice machine invariants — claim/slice state alignment and immutability hints."""
    plan = bundle.plan
    violations: list[AuditViolation] = []

    for slice_id, record in plan.slices.items():
        if record.state == SliceState.CLAIMED:
            claim = plan.session_claim
            if claim is None:
                violations.append(
                    AuditViolation(
                        check="slice_states_valid",
                        message=f"slice {slice_id} is claimed but no session claim exists",
                        path=f"plan.slices.{slice_id}.state",
                    )
                )
            elif claim.slice_id != slice_id:
                violations.append(
                    AuditViolation(
                        check="slice_states_valid",
                        message=(
                            f"slice {slice_id} is claimed but session claim "
                            f"is for {claim.slice_id}"
                        ),
                        path=f"plan.slices.{slice_id}.state",
                    )
                )

    claim = plan.session_claim
    if claim is not None:
        record = plan.slices.get(claim.slice_id)
        if record is not None and record.state != SliceState.CLAIMED:
            violations.append(
                AuditViolation(
                    check="slice_states_valid",
                    message=(
                        f"session claim for {claim.slice_id} but slice state is "
                        f"{record.state.value}"
                    ),
                    path=f"plan.slices.{claim.slice_id}.state",
                )
            )

    return violations


def _check_approval_files_match_index(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC git-native layout — approvals_index matches ``approvals/`` files."""
    plan = bundle.plan
    violations: list[AuditViolation] = []
    index_ids = set(plan.approvals_index)
    file_ids = set(bundle.approvals.keys())

    for approval_id in sorted(index_ids - file_ids):
        violations.append(
            AuditViolation(
                check="approval_files_match_index",
                message=f"approvals_index lists {approval_id} but file is missing",
                path=f"approvals/{approval_id}.json",
            )
        )

    for approval_id in sorted(file_ids - index_ids):
        violations.append(
            AuditViolation(
                check="approval_files_match_index",
                message=f"approval file {approval_id} is not listed in approvals_index",
                path=f"approvals/{approval_id}.json",
            )
        )

    return violations


def _check_pitch_queue_consistent(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC pitch queue — ids exist in pitches; no duplicates."""
    plan = bundle.plan
    violations: list[AuditViolation] = []
    seen: set[str] = set()

    for pitch_id in plan.pitch_queue:
        if pitch_id in seen:
            violations.append(
                AuditViolation(
                    check="pitch_queue_consistent",
                    message=f"duplicate pitch id in pitch_queue: {pitch_id}",
                    path="plan.pitch_queue",
                )
            )
        seen.add(pitch_id)
        if pitch_id not in plan.pitches:
            violations.append(
                AuditViolation(
                    check="pitch_queue_consistent",
                    message=f"pitch_queue references unknown pitch: {pitch_id}",
                    path="plan.pitch_queue",
                )
            )

    return violations


def _check_dirty_recovery_state(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC Dirty machine — dirty_reason required for transition_pending / conflict."""
    plan = bundle.plan
    violations: list[AuditViolation] = []

    if plan.dirty in (DirtyState.TRANSITION_PENDING, DirtyState.CONFLICT):
        if plan.dirty_reason is None:
            violations.append(
                AuditViolation(
                    check="dirty_recovery_state",
                    message=(
                        f"dirty is {plan.dirty.value} but dirty_reason is unset"
                    ),
                    path="plan.dirty_reason",
                )
            )
    elif plan.dirty == DirtyState.CLEAN and plan.dirty_reason is not None:
        violations.append(
            AuditViolation(
                check="dirty_recovery_state",
                message=(
                    f"dirty is clean but dirty_reason is {plan.dirty_reason.value}"
                ),
                path="plan.dirty_reason",
            )
        )

    return violations


def _check_revision_non_negative(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC Revision — manifest revision is a non-negative monotonic integer."""
    if bundle.manifest.revision < 0:
        return [
            AuditViolation(
                check="revision_non_negative",
                message=f"manifest revision must be >= 0; got {bundle.manifest.revision}",
                path="manifest.revision",
            )
        ]
    return []


def _check_no_orphan_pending_blocking(bundle: RepoPlanBundle) -> list[AuditViolation]:
    """SDLC Approval machine — pending bet/ship/cut gates reference valid pitch context."""
    plan = bundle.plan
    violations: list[AuditViolation] = []

    for approval_id in blocking_approval_ids(bundle):
        approval = bundle.approvals.get(approval_id)
        if approval is None:
            continue

        pitch_id = approval.target_pitch_id
        if pitch_id is None:
            violations.append(
                AuditViolation(
                    check="no_orphan_pending_blocking",
                    message=(
                        f"pending blocking approval {approval_id} "
                        f"({approval.kind.value}) has no target_pitch_id"
                    ),
                    path=f"approvals/{approval_id}.json",
                )
            )
            continue

        pitch = plan.pitches.get(pitch_id)
        if pitch is None:
            violations.append(
                AuditViolation(
                    check="no_orphan_pending_blocking",
                    message=(
                        f"pending blocking approval {approval_id} "
                        f"references unknown pitch {pitch_id}"
                    ),
                    path=f"approvals/{approval_id}.json",
                )
            )
            continue

        if approval.kind == ApprovalKind.BET and pitch.state != PitchState.SHAPED:
            violations.append(
                AuditViolation(
                    check="no_orphan_pending_blocking",
                    message=(
                        f"pending bet approval {approval_id} targets pitch "
                        f"{pitch_id} in state {pitch.state.value}; expected shaped"
                    ),
                    path=f"approvals/{approval_id}.json",
                )
            )
        elif approval.kind in (ApprovalKind.SHIP, ApprovalKind.CUT):
            if pitch.state != PitchState.ACTIVE:
                violations.append(
                    AuditViolation(
                        check="no_orphan_pending_blocking",
                        message=(
                            f"pending {approval.kind.value} approval {approval_id} "
                            f"targets pitch {pitch_id} in state {pitch.state.value}; "
                            "expected active"
                        ),
                        path=f"approvals/{approval_id}.json",
                    )
                )

    return violations
