"""Pure-read WorkOrder projection for RepoPlan control (C10)."""

from __future__ import annotations

import os
import subprocess
from uuid import uuid4
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from circleai.betting.eligibility import head_eligible_shaped_pitch_id
from circleai.logging.configure import get_logger
from circleai import __version__
from circleai.betting.sync import active_pitch_id
from circleai.consent.guards import blocking_approval_ids, has_blocking_approval
from circleai.dispatch.guards import open_slices_in_backlog
from circleai.execution.guards import claim_is_expired
from circleai.git_sor.adapter import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.knowledge.service import AdrSummary, pack_accepted_adrs
from circleai.host_enforcement.git_ctx import get_commit_files
from circleai.models.enums import (
    ApprovalKind,
    ApprovalStatus,
    DirtyReason,
    DirtyState,
    DispatchState,
    FailFastSubtype,
    PitchState,
    SliceState,
    WorkOrderAction,
)
from circleai.models.envelopes import SuccessEnvelope
from circleai.models.plan import Plan, SessionClaim
from circleai.models.work_order import WorkOrder
from circleai.plan_integrity.dirty import stub_work_order
from circleai.workspace.verify import VerifyStatus, verify_pending_apply

if TYPE_CHECKING:
    from circleai.workspace.models import PendingApply
    from circleai.workspace.store import WorkspaceStore

_log = get_logger("circleai.orientation")

ADR_KINDS: frozenset[ApprovalKind] = frozenset(
    {
        ApprovalKind.ADR_CREATE,
        ApprovalKind.ADR_DEPRECATE,
        ApprovalKind.ADR_SUPERSEDE,
    }
)

_EMPTY_BACKLOG_ACTIONS: dict[DispatchState, WorkOrderAction] = {
    DispatchState.EMPTY_BACKLOG_FILL_GAP: WorkOrderAction.FILL_GAP,
    DispatchState.EMPTY_BACKLOG_READY_TO_SHIP: WorkOrderAction.READY_TO_SHIP,
    DispatchState.EMPTY_BACKLOG_NEEDS_REPLAN: WorkOrderAction.NEEDS_REPLAN,
}


def _resolve_adapter(repo: Path | str | GitSorAdapter) -> GitSorAdapter:
    if isinstance(repo, GitSorAdapter):
        return repo
    root = Path(repo) if isinstance(repo, str) else repo
    return GitSorAdapter(repo_root=root)


def pending_adr_approval_ids(bundle: RepoPlanBundle) -> list[str]:
    """Return ids of pending ADR Approvals (non-blocking for arm/session)."""
    return [
        approval_id
        for approval_id in bundle.plan.approvals_index
        if (approval := bundle.approvals.get(approval_id)) is not None
        and approval.status == ApprovalStatus.PENDING
        and approval.kind in ADR_KINDS
    ]


def _head_sha(adapter: GitSorAdapter) -> str | None:
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=adapter.root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def _has_uncommitted_circleai(adapter: GitSorAdapter) -> bool:
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", ".circleai/"],
        cwd=adapter.root,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return False
    return bool(result.stdout.strip())


def _get_pending_apply(
    workspace_store: WorkspaceStore,
    repo_root: Path,
) -> PendingApply | None:
    workspace = workspace_store.get_or_create_workspace(repo_root)
    return workspace_store.get_pending_apply(workspace.id)


def _maybe_sync_last_sor_sha(
    adapter: GitSorAdapter,
    bundle: RepoPlanBundle,
    workspace_store: WorkspaceStore,
) -> None:
    head_sha = _head_sha(adapter)
    if head_sha is None or bundle.manifest.last_sor_sha == head_sha:
        return
    try:
        changed_files = get_commit_files(adapter.root, head_sha)
    except RuntimeError as exc:
        _log.warning(
            "last_sor_sha_sync_skipped",
            repo_root=str(adapter.root),
            head_sha=head_sha,
            reason="get_commit_files_failed",
            error=str(exc),
        )
        return
    if not any(path.startswith(".circleai/") for path in changed_files):
        return

    bundle.manifest.last_sor_sha = head_sha
    workspace = workspace_store.find_workspace(adapter.root)
    if workspace is None:
        return
    manifest_row = workspace_store.get_manifest(workspace.id)
    if manifest_row is None:
        return
    workspace_store.upsert_manifest(
        workspace.id,
        revision=manifest_row.revision,
        last_sor_sha=head_sha,
        content_hashes=manifest_row.content_hashes,
        indexes=manifest_row.indexes,
    )


def _build_warnings(
    adapter: GitSorAdapter,
    *,
    pending: PendingApply | None = None,
    uncommitted_sor: bool = False,
) -> list[str]:
    warnings: list[str] = []
    if pending is not None:
        warnings.append(f"pending_apply: {pending.action} {pending.bundle_hash[:12]}")
    if uncommitted_sor:
        warnings.append(
            "uncommitted_sor: durable apply on disk; commit .circleai/ before next durable mutator"
        )
    shas = adapter.unpushed_commit_shas()
    if shas:
        warnings.append(f"unpushed_commits: {len(shas)} local commit(s) not on upstream")
    expected = os.environ.get("CIRCLEAI_EXPECTED_VERSION")
    if expected and expected != __version__:
        warnings.append(
            f"version_mismatch: runtime={__version__} expected={expected} "
            "(update CIRCLEAI_INSTALL or reinstall Cursor plugin)"
        )
    return warnings


def _adr_summary_dict(summary: AdrSummary) -> dict[str, Any]:
    return {
        "id": summary.id,
        "status": summary.status.value,
        "title": summary.title,
        "supersedes": summary.supersedes,
    }


def _build_pack(bundle: RepoPlanBundle) -> dict[str, Any]:
    plan = bundle.plan
    pack: dict[str, Any] = {
        "pitch_queue": list(plan.pitch_queue),
        "backlog_order": list(plan.backlog_order),
        "product_version": __version__,
    }

    active = active_pitch_id(plan)
    if active is not None:
        pack["active_pitch_id"] = active

    head = head_eligible_shaped_pitch_id(plan)
    if head is not None:
        pack["head_eligible_shaped_pitch_id"] = head

    if plan.dispatch.armed_slice_id is not None:
        pack["armed_slice_id"] = plan.dispatch.armed_slice_id

    if plan.session_claim is not None:
        claim = plan.session_claim
        pack["lease"] = {
            "slice_id": claim.slice_id,
            "holder": claim.holder,
            "claimed_at": claim.claimed_at.isoformat(),
            "expires_at": claim.expires_at.isoformat(),
        }

    blocking = blocking_approval_ids(bundle)
    if blocking:
        pack["pending_blocking_approval_ids"] = blocking

    adr_pending = pending_adr_approval_ids(bundle)
    if adr_pending:
        pack["pending_adr_approval_ids"] = adr_pending

    accepted = pack_accepted_adrs(bundle)
    if accepted:
        pack["accepted_adrs"] = [_adr_summary_dict(summary) for summary in accepted]

    return pack


def _queue_head_intent_pitch_id(plan: Plan) -> str | None:
    if not plan.pitch_queue:
        return None
    head_id = plan.pitch_queue[0]
    pitch = plan.pitches.get(head_id)
    if pitch is not None and pitch.state == PitchState.INTENT:
        return head_id
    return None


def _claimed_slice_id(plan: Plan) -> str | None:
    claim = plan.session_claim
    if claim is not None:
        return claim.slice_id
    for slice_id, record in plan.slices.items():
        if record.state == SliceState.CLAIMED:
            return slice_id
    return None


def _session_id_for_slice(plan: Plan, slice_id: str) -> str | None:
    claim = plan.session_claim
    if claim is not None and claim.slice_id == slice_id:
        return claim.holder
    record = plan.slices.get(slice_id)
    if record is not None:
        return record.holder
    return None


def _has_active_session(plan: Plan, *, now: datetime | None) -> bool:
    if plan.dispatch.state == DispatchState.SESSION_ACTIVE:
        return True
    claim = plan.session_claim
    return claim is not None and not claim_is_expired(claim, now=now)


def _work_order_with_context(
    bundle: RepoPlanBundle,
    *,
    include_pack: bool,
    warnings: list[str],
    **work_order_fields: Any,
) -> WorkOrder:
    plan = bundle.plan
    return WorkOrder(
        revision=bundle.manifest.revision,
        dirty=plan.dirty,
        dirty_reason=plan.dirty_reason,
        pack=_build_pack(bundle) if include_pack else None,
        warnings=list(warnings),
        **work_order_fields,
    )


def _project_work_order(
    bundle: RepoPlanBundle,
    adapter: GitSorAdapter,
    *,
    now: datetime | None,
    include_pack: bool,
    warnings: list[str],
) -> WorkOrder:
    plan = bundle.plan
    revision = bundle.manifest.revision

    if plan.dirty in (DirtyState.TRANSITION_PENDING, DirtyState.CONFLICT):
        work_order = stub_work_order(revision=revision, plan=plan)
        if include_pack:
            work_order.pack = _build_pack(bundle)
        work_order.warnings = list(warnings)
        return work_order

    claim = plan.session_claim
    if claim is not None and claim_is_expired(claim, now=now):
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.RECLAIM_OR_ABANDON,
            args={
                "slice_id": claim.slice_id,
                "holder": claim.holder,
                "expires_at": claim.expires_at.isoformat(),
                "actions": ["reclaim", "abandon_claim"],
            },
            rationale="SessionClaim lease expired; reclaim or abandon",
        )

    if _has_active_session(plan, now=now):
        slice_id = _claimed_slice_id(plan)
        session_id = _session_id_for_slice(plan, slice_id) if slice_id else None
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.COMPLETE_SLICE,
            args={
                "slice_id": slice_id,
                "session_id": session_id,
                "alternatives": [WorkOrderAction.FAIL_FAST.value],
                "fail_fast_subtypes": [subtype.value for subtype in FailFastSubtype],
            },
            rationale="Active session; complete slice with product evidence or fail_fast",
        )

    if plan.dispatch.state == DispatchState.DISPATCH_ARMED:
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.START_SLICE,
            args={
                "slice_id": plan.dispatch.armed_slice_id,
                "session_id": str(uuid4()),
            },
            rationale="Dispatch is armed; agent may start_slice with session_id from WorkOrder args",
        )

    if has_blocking_approval(bundle):
        approval_ids = blocking_approval_ids(bundle)
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.WAIT_FOR_APPROVAL,
            args={"approval_ids": approval_ids},
            rationale="Blocking approval pending; wait for human resolve_gate",
        )

    if plan.dispatch.state == DispatchState.AWAIT_DISPATCH:
        open_slices = open_slices_in_backlog(plan)
        candidate = open_slices[0] if open_slices else None
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.AWAIT_DISPATCH,
            args={
                "candidate_slice_id": candidate,
                "active_pitch_id": active_pitch_id(plan),
            },
            rationale="Dispatch awaits human arm_dispatch before start_slice",
        )

    if plan.dispatch.state in _EMPTY_BACKLOG_ACTIONS:
        action = _EMPTY_BACKLOG_ACTIONS[plan.dispatch.state]
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=action,
            args={"active_pitch_id": active_pitch_id(plan)},
            rationale=f"Active pitch backlog empty; next step is {action.value}",
        )

    head_shaped = head_eligible_shaped_pitch_id(plan)
    if head_shaped is not None:
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.PROPOSE_GATE,
            args={"kind": ApprovalKind.BET.value, "pitch_id": head_shaped},
            rationale="Head eligible shaped pitch ready for bet gate proposal",
        )

    adr_pending = pending_adr_approval_ids(bundle)
    if adr_pending:
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.WAIT_FOR_APPROVAL,
            args={"approval_ids": adr_pending},
            rationale="Pending ADR gate awaiting human resolve_gate",
        )

    if not plan.pitches:
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.PITCH_UPSERT,
            args={},
            rationale="No pitches yet; start shaping with pitch_upsert",
        )

    head_intent = _queue_head_intent_pitch_id(plan)
    if head_intent is not None:
        return _work_order_with_context(
            bundle,
            include_pack=include_pack,
            warnings=warnings,
            action=WorkOrderAction.PITCH_MARK_SHAPED,
            args={"pitch_id": head_intent},
            rationale="Queue-head pitch is intent; mark shaped when fields are complete",
        )

    return _work_order_with_context(
        bundle,
        include_pack=include_pack,
        warnings=warnings,
        action=WorkOrderAction.IDLE,
        args={},
        rationale="No actionable work under current RepoPlan state",
    )


def orient(
    repo: Path | str | GitSorAdapter,
    *,
    now: datetime | None = None,
    include_pack: bool = True,
    workspace_store: WorkspaceStore | None = None,
) -> SuccessEnvelope:
    """Load RepoPlan and return exactly one WorkOrder (SDLC orient; pure read)."""
    adapter = _resolve_adapter(repo)
    pending = None
    verify_outcome = None

    if workspace_store is not None:
        verify_outcome = verify_pending_apply(adapter.root, workspace_store)
        pending = _get_pending_apply(workspace_store, adapter.root)

    bundle = adapter.load()
    plan = bundle.plan

    if (
        workspace_store is not None
        and verify_outcome is not None
        and verify_outcome.status == VerifyStatus.FAILED
    ):
        plan.dirty = DirtyState.CONFLICT
        plan.dirty_reason = DirtyReason.APPLY_FAILED
        if verify_outcome.recovery is not None:
            plan.recovery = verify_outcome.recovery
        pending = _get_pending_apply(workspace_store, adapter.root)

    uncommitted_sor = False
    if (
        workspace_store is not None
        and pending is None
        and plan.dirty == DirtyState.CLEAN
    ):
        uncommitted_sor = _has_uncommitted_circleai(adapter)
        if not uncommitted_sor:
            _maybe_sync_last_sor_sha(adapter, bundle, workspace_store)

    warnings = _build_warnings(
        adapter,
        pending=pending,
        uncommitted_sor=uncommitted_sor,
    )
    work_order = _project_work_order(
        bundle,
        adapter,
        now=now,
        include_pack=include_pack,
        warnings=warnings,
    )
    return SuccessEnvelope(
        revision=bundle.manifest.revision,
        dirty=plan.dirty,
        dirty_reason=plan.dirty_reason,
        work_order=work_order,
    )
