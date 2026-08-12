"""TransitionApi tool handlers — domain dispatch and envelope shaping (C11)."""

from __future__ import annotations

from functools import wraps
from typing import Any
from uuid import UUID

from sqlalchemy.exc import OperationalError

from circleai.betting import PitchFields, patch_pitch, pitch_mark_shaped, pitch_reorder, pitch_upsert
from circleai.consent import propose_gate, resolve_gate
from circleai.config import get_settings
from circleai.dispatch import arm_dispatch
from circleai.execution import (
    SliceDef,
    SplitChild,
    backlog_upsert,
    complete_slice,
    fail_fast,
    start_slice,
    unblock,
)
from circleai.knowledge.service import adr_get, adr_list
from circleai.issues.db import uow_scope
from circleai.issues.exceptions import (
    InvalidIssueTypeError,
    InvalidReporterActorError,
    InvalidTransitionError,
    IssueNotFoundError,
    IssuesError,
)
from circleai.logging.context import request_context
from circleai.logging.instrument import with_instrumentation
from circleai.issues.service import IssuesService
from circleai.issues.status import IssueStatus
from circleai.releases.exceptions import ReleaseNotFoundError
from circleai.models.approval import ApprovalDraft
from circleai.models.enums import Actor, AdrStatus, FailFastSubtype, RejectionCode
from circleai.models.envelopes import RejectionEnvelope, SuccessEnvelope
from circleai.orientation.service import orient
from circleai.transition_api.context import TransitionContext, workspace_integrity_scope, workspace_orient_scope
from circleai.transition_api.serialize import (
    adr_get_response,
    adr_list_response,
    envelope_to_dict,
    issue_get_response,
    issue_list_response,
    issue_mutation_response,
    issue_to_dict,
    issues_error_response,
)

_SESSION_REQUIRED_FAIL_FAST = frozenset(
    {
        FailFastSubtype.ABANDON_CLAIM,
        FailFastSubtype.SPLIT_SLICE,
        FailFastSubtype.BLOCKED,
    }
)

_READ_ONLY_REPO_PLAN_TOOLS = frozenset({"adr_list", "adr_get"})


def with_request_uow(handler):
    """Wrap a TransitionApi handler in request-scoped UoW when DATABASE_URL is set."""

    @wraps(handler)
    def wrapper(ctx: TransitionContext, **kwargs: Any) -> dict[str, Any]:
        if get_settings().database_url is None:
            return handler(ctx, **kwargs)
        with uow_scope():
            return handler(ctx, **kwargs)

    return wrapper


with_repo_plan_uow = with_request_uow


def with_request_context(handler):
    """Wrap a TransitionApi handler in per-call request_id context."""

    @wraps(handler)
    def wrapper(ctx: TransitionContext, **kwargs: Any) -> dict[str, Any]:
        with request_context():
            return handler(ctx, **kwargs)

    return wrapper


def _register_handler(name: str, handler):
    handler = with_instrumentation(name, handler)
    if name not in _READ_ONLY_REPO_PLAN_TOOLS:
        handler = with_request_uow(handler)
    return with_request_context(handler)


def _facade_reject(
    ctx: TransitionContext,
    message: str,
    *,
    code: RejectionCode = RejectionCode.GUARD_FAILED,
    actor: Actor | None = None,
) -> dict[str, Any]:
    bundle = ctx.integrity._load_bundle()
    envelope = RejectionEnvelope(
        code=code,
        message=message,
        actor=actor,
        revision=bundle.manifest.revision,
        dirty=bundle.plan.dirty,
        dirty_reason=bundle.plan.dirty_reason,
    )
    return envelope_to_dict(_finalize_envelope(ctx, envelope))


def _parse_actor(
    ctx: TransitionContext,
    raw: Any,
    *,
    required: bool = True,
) -> tuple[Actor | None, dict[str, Any] | None]:
    if raw is None:
        if not required:
            return None, None
        return None, _facade_reject(ctx, "actor is required on mutators", code=RejectionCode.ILLEGAL_ACTOR)
    try:
        return Actor(raw), None
    except ValueError:
        return None, _facade_reject(
            ctx,
            f"invalid actor: {raw!r}",
            code=RejectionCode.ILLEGAL_ACTOR,
        )


def _reject_human_only(
    ctx: TransitionContext,
    actor: Actor,
    tool_name: str,
) -> dict[str, Any] | None:
    if actor == Actor.AGENT:
        return _facade_reject(
            ctx,
            f"{tool_name} requires actor=human",
            code=RejectionCode.ILLEGAL_ACTOR,
            actor=actor,
        )
    return None


def _require_session(
    ctx: TransitionContext,
    session_id: Any,
    *,
    tool_name: str,
) -> dict[str, Any] | None:
    if not session_id:
        return _facade_reject(ctx, f"{tool_name} requires session_id")
    return None


def _finalize_envelope(
    ctx: TransitionContext,
    envelope: SuccessEnvelope | RejectionEnvelope,
) -> SuccessEnvelope | RejectionEnvelope:
    """Attach fresh WorkOrder from orient; mutators must return next WorkOrder."""
    with workspace_orient_scope(ctx) as workspace_store:
        orient_env = orient(ctx.adapter, workspace_store=workspace_store)
    if envelope.ok:
        revision = orient_env.revision
        dirty = orient_env.dirty
        dirty_reason = orient_env.dirty_reason
        if isinstance(envelope, SuccessEnvelope) and envelope.pending_apply:
            revision = envelope.revision
            dirty = envelope.dirty
            dirty_reason = envelope.dirty_reason
        apply_updates: dict[str, Any] = {}
        if isinstance(envelope, SuccessEnvelope):
            if envelope.file_bundle is not None:
                apply_updates["file_bundle"] = envelope.file_bundle
            if envelope.bundle_hash is not None:
                apply_updates["bundle_hash"] = envelope.bundle_hash
            if envelope.apply_mode is not None:
                apply_updates["apply_mode"] = envelope.apply_mode
            if envelope.pending_apply:
                apply_updates["pending_apply"] = True
            if envelope.commit_reminder is not None:
                apply_updates["commit_reminder"] = envelope.commit_reminder
            if envelope.suggested_commit_message is not None:
                apply_updates["suggested_commit_message"] = envelope.suggested_commit_message
        return SuccessEnvelope(
            revision=revision,
            dirty=dirty,
            dirty_reason=dirty_reason,
            work_order=orient_env.work_order,
            **apply_updates,
        )
    updates: dict[str, Any] = {}
    if envelope.work_order is None:
        updates["work_order"] = orient_env.work_order
    if envelope.revision is None:
        updates["revision"] = orient_env.revision
    if envelope.dirty is None:
        updates["dirty"] = orient_env.dirty
        updates["dirty_reason"] = orient_env.dirty_reason
    if updates:
        return envelope.model_copy(update=updates)
    return envelope


def _mutator_response(
    ctx: TransitionContext,
    envelope: SuccessEnvelope | RejectionEnvelope,
) -> dict[str, Any]:
    return envelope_to_dict(_finalize_envelope(ctx, envelope))


def handle_orient(ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
    with workspace_orient_scope(ctx) as workspace_store:
        return envelope_to_dict(orient(ctx.adapter, workspace_store=workspace_store))


def handle_arm_dispatch(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int,
    slice_id: str | None = None,
    cancel: bool = False,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    assert parsed_actor is not None
    if reject := _reject_human_only(ctx, parsed_actor, "arm_dispatch"):
        return reject
    with workspace_integrity_scope(ctx) as integrity:
        result = arm_dispatch(
            integrity,
            actor=parsed_actor,
            expected_revision=expected_revision,
            slice_id=slice_id,
            cancel=cancel,
        )
    return _mutator_response(ctx, result)


def handle_start_slice(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int,
    slice_id: str,
    session_id: Any,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    if reject := _require_session(ctx, session_id, tool_name="start_slice"):
        return reject
    with workspace_integrity_scope(ctx) as integrity:
        result = start_slice(
            integrity,
            slice_id=slice_id,
            session_id=str(session_id),
            expected_revision=expected_revision,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_complete_slice(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int,
    slice_id: str,
    session_id: Any,
    head_sha: str | None = None,
    empty_judgment: str | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    if reject := _require_session(ctx, session_id, tool_name="complete_slice"):
        return reject
    with workspace_integrity_scope(ctx) as integrity:
        result = complete_slice(
            integrity,
            slice_id=slice_id,
            session_id=str(session_id),
            expected_revision=expected_revision,
            head_sha=head_sha,
            empty_judgment=empty_judgment,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_fail_fast(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int,
    slice_id: str,
    subtype: str,
    session_id: Any = None,
    abandon_outcome: str = "open",
    blocked_reason: str | None = None,
    split_children: list[dict[str, Any]] | None = None,
    split_backlog_order: list[str] | None = None,
    replan_backlog_order: list[str] | None = None,
    replan_slices: dict[str, dict[str, Any]] | None = None,
    reshape_gate_kind: str = "cut",
    approval_id: str | None = None,
    empty_judgment: str | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    resolved_subtype = FailFastSubtype(subtype)
    if resolved_subtype in _SESSION_REQUIRED_FAIL_FAST:
        if reject := _require_session(ctx, session_id, tool_name="fail_fast"):
            return reject
    children = None
    if split_children is not None:
        children = [SplitChild.model_validate(item) for item in split_children]
    replan_slice_defs = None
    if replan_slices is not None:
        replan_slice_defs = {
            sid: SliceDef.model_validate(defn) for sid, defn in replan_slices.items()
        }
    with workspace_integrity_scope(ctx) as integrity:
        result = fail_fast(
            integrity,
            slice_id=slice_id,
            subtype=resolved_subtype,
            expected_revision=expected_revision,
            session_id=str(session_id) if session_id is not None else None,
            abandon_outcome=abandon_outcome,
            blocked_reason=blocked_reason,
            split_children=children,
            split_backlog_order=split_backlog_order,
            replan_backlog_order=replan_backlog_order,
            replan_slices=replan_slice_defs,
            reshape_gate_kind=reshape_gate_kind,
            approval_id=approval_id,
            empty_judgment=empty_judgment,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_propose_gate(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int,
    kind: str,
    approval_id: str | None = None,
    target_pitch_id: str | None = None,
    target_adr_id: str | None = None,
    draft: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    normalized_draft = ApprovalDraft.model_validate(draft) if draft is not None else None
    with workspace_integrity_scope(ctx) as integrity:
        result = propose_gate(
            integrity,
            kind=kind,
            expected_revision=expected_revision,
            actor=parsed_actor,
            approval_id=approval_id,
            target_pitch_id=target_pitch_id,
            target_adr_id=target_adr_id,
            draft=normalized_draft,
        )
    return _mutator_response(ctx, result)


def handle_resolve_gate(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int,
    approval_id: str,
    resolution: str,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    assert parsed_actor is not None
    if reject := _reject_human_only(ctx, parsed_actor, "resolve_gate"):
        return reject
    with workspace_integrity_scope(ctx) as integrity:
        result = resolve_gate(
            integrity,
            approval_id=approval_id,
            resolution=resolution,
            expected_revision=expected_revision,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_pitch_upsert(
    ctx: TransitionContext,
    *,
    actor: Any,
    pitch_id: str,
    queue_position: int | None = None,
    fields: dict[str, Any] | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    pitch_fields = PitchFields.model_validate(fields or {})
    with workspace_integrity_scope(ctx) as integrity:
        result = pitch_upsert(
            integrity,
            pitch_id=pitch_id,
            queue_position=queue_position,
            fields=pitch_fields,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_pitch_mark_shaped(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int,
    pitch_id: str,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    with workspace_integrity_scope(ctx) as integrity:
        result = pitch_mark_shaped(
            integrity,
            pitch_id=pitch_id,
            expected_revision=expected_revision,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_pitch_reorder(
    ctx: TransitionContext,
    *,
    actor: Any,
    ordered_ids: list[str],
    expected_revision: int | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    with workspace_integrity_scope(ctx) as integrity:
        result = pitch_reorder(
            integrity,
            ordered_ids=ordered_ids,
            expected_revision=expected_revision,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_patch_pitch(
    ctx: TransitionContext,
    *,
    actor: Any,
    pitch_id: str,
    field: str,
    value: str,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    with workspace_integrity_scope(ctx) as integrity:
        result = patch_pitch(
            integrity,
            pitch_id=pitch_id,
            field=field,
            value=value,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_backlog_upsert(
    ctx: TransitionContext,
    *,
    actor: Any,
    slices: list[dict[str, Any]],
    backlog_order: list[str],
    gap_fill: bool = False,
    expected_revision: int | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    slice_defs: dict[str, SliceDef] = {}
    for item in slices:
        slice_id = item["id"]
        slice_defs[slice_id] = SliceDef(
            title=item.get("title", slice_id),
            done_when=item.get("done_when", ""),
            path_hints=item.get("path_hints", []),
        )
    with workspace_integrity_scope(ctx) as integrity:
        result = backlog_upsert(
            integrity,
            slices=slice_defs,
            backlog_order=backlog_order,
            gap_fill=gap_fill,
            expected_revision=expected_revision,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_unblock(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int,
    slice_id: str,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    with workspace_integrity_scope(ctx) as integrity:
        result = unblock(
            integrity,
            slice_id=slice_id,
            expected_revision=expected_revision,
            actor=parsed_actor,
        )
    return _mutator_response(ctx, result)


def handle_fix_tree(
    ctx: TransitionContext,
    *,
    actor: Any,
    expected_revision: int | None = None,
    force_sor: bool = True,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    assert parsed_actor is not None
    if reject := _reject_human_only(ctx, parsed_actor, "fix_tree"):
        return reject
    with workspace_integrity_scope(ctx) as integrity:
        result = integrity.fix_tree(
            actor=parsed_actor,
            expected_revision=expected_revision,
            force_sor=force_sor,
        )
    return _mutator_response(ctx, result)


def handle_adr_list(
    ctx: TransitionContext,
    *,
    status: str | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    bundle = ctx.integrity._load_bundle()
    filter_status = AdrStatus(status) if status is not None else None
    summaries = adr_list(ctx.integrity, status=filter_status)
    return adr_list_response(
        revision=bundle.manifest.revision,
        dirty=bundle.plan.dirty,
        dirty_reason=bundle.plan.dirty_reason,
        summaries=summaries,
    )


def handle_adr_get(ctx: TransitionContext, *, adr_id: str, **_kwargs: Any) -> dict[str, Any]:
    bundle = ctx.integrity._load_bundle()
    document = adr_get(ctx.integrity, adr_id)
    return adr_get_response(
        revision=bundle.manifest.revision,
        dirty=bundle.plan.dirty,
        dirty_reason=bundle.plan.dirty_reason,
        document=document,
    )


def _plan_snapshot(ctx: TransitionContext) -> tuple[int, Any, Any]:
    bundle = ctx.integrity._load_bundle()
    return bundle.manifest.revision, bundle.plan.dirty, bundle.plan.dirty_reason


def _issues_domain_error(exc: IssuesError) -> dict[str, Any]:
    if isinstance(exc, IssueNotFoundError):
        return issues_error_response(str(exc), code="not_found")
    if isinstance(exc, InvalidIssueTypeError):
        return issues_error_response(str(exc), code="invalid_issue_type")
    if isinstance(exc, InvalidReporterActorError):
        return issues_error_response(str(exc), code="illegal_actor")
    if isinstance(exc, InvalidTransitionError):
        return issues_error_response(str(exc), code="invalid_transition")
    return issues_error_response(str(exc), code="issues_error")


def _issues_unavailable_error(exc: Exception) -> dict[str, Any]:
    return issues_error_response(str(exc), code="issues_unavailable")


def _parse_issue_id(raw: str) -> tuple[UUID | None, dict[str, Any] | None]:
    try:
        return UUID(raw), None
    except ValueError:
        return None, issues_error_response(
            f"invalid issue_id: {raw!r}",
            code="invalid_issue_id",
        )


def handle_issue_create(
    ctx: TransitionContext,
    *,
    type: str,
    title: str,
    description: str = "",
    actor: Any,
    session_id: Any = None,
    target_release: str | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    assert parsed_actor is not None
    revision, dirty, dirty_reason = _plan_snapshot(ctx)
    try:
        with uow_scope() as session:
            service = IssuesService(session)
            issue = service.create(
                type_code=type,
                title=title,
                description=description,
                reporter_actor=parsed_actor.value,
                reporter_session_id=str(session_id) if session_id else None,
                target_release=target_release,
            )
            issue_payload = issue_to_dict(issue)
    except RuntimeError as exc:
        if "DATABASE_URL" in str(exc):
            return _issues_unavailable_error(exc)
        raise
    except OperationalError as exc:
        return _issues_unavailable_error(exc)
    except ReleaseNotFoundError as exc:
        return issues_error_response(str(exc), code="release_not_found")
    except IssuesError as exc:
        return _issues_domain_error(exc)
    return issue_mutation_response(
        revision=revision,
        dirty=dirty,
        dirty_reason=dirty_reason,
        issue=issue_payload,
    )


def handle_issue_list(
    ctx: TransitionContext,
    *,
    type: str | None = None,
    status: str | None = None,
    target_release: str | None = None,
    fixed_in_release: str | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    revision, dirty, dirty_reason = _plan_snapshot(ctx)
    filter_status = IssueStatus(status) if status is not None else None
    try:
        with uow_scope() as session:
            service = IssuesService(session)
            issues = service.list(
                type_code=type,
                status=filter_status,
                target_release=target_release,
                fixed_in_release=fixed_in_release,
            )
            issue_payloads = [issue_to_dict(item) for item in issues]
    except RuntimeError as exc:
        if "DATABASE_URL" in str(exc):
            return _issues_unavailable_error(exc)
        raise
    except OperationalError as exc:
        return _issues_unavailable_error(exc)
    except (InvalidIssueTypeError, ValueError) as exc:
        return issues_error_response(str(exc), code="invalid_issue_type")
    except ReleaseNotFoundError as exc:
        return issues_error_response(str(exc), code="release_not_found")
    except IssuesError as exc:
        return _issues_domain_error(exc)
    return issue_list_response(
        revision=revision,
        dirty=dirty,
        dirty_reason=dirty_reason,
        issues=issue_payloads,
    )


def handle_issue_get(ctx: TransitionContext, *, issue_id: str, **_kwargs: Any) -> dict[str, Any]:
    parsed_id, err = _parse_issue_id(issue_id)
    if err is not None:
        return err
    assert parsed_id is not None
    revision, dirty, dirty_reason = _plan_snapshot(ctx)
    try:
        with uow_scope() as session:
            service = IssuesService(session)
            issue = service.get(parsed_id)
            issue_payload = issue_to_dict(issue)
    except RuntimeError as exc:
        if "DATABASE_URL" in str(exc):
            return _issues_unavailable_error(exc)
        raise
    except OperationalError as exc:
        return _issues_unavailable_error(exc)
    except IssuesError as exc:
        return _issues_domain_error(exc)
    return issue_get_response(
        revision=revision,
        dirty=dirty,
        dirty_reason=dirty_reason,
        issue=issue_payload,
    )


def handle_issue_accept(
    ctx: TransitionContext,
    *,
    actor: Any,
    issue_id: str,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    assert parsed_actor is not None
    if reject := _reject_human_only(ctx, parsed_actor, "issue_accept"):
        return reject
    parsed_uuid, id_err = _parse_issue_id(issue_id)
    if id_err is not None:
        return id_err
    assert parsed_uuid is not None
    revision, dirty, dirty_reason = _plan_snapshot(ctx)
    try:
        with uow_scope() as session:
            service = IssuesService(session)
            issue = service.accept(parsed_uuid)
            issue_payload = issue_to_dict(issue)
    except RuntimeError as exc:
        if "DATABASE_URL" in str(exc):
            return _issues_unavailable_error(exc)
        raise
    except OperationalError as exc:
        return _issues_unavailable_error(exc)
    except IssuesError as exc:
        return _issues_domain_error(exc)
    return issue_mutation_response(
        revision=revision,
        dirty=dirty,
        dirty_reason=dirty_reason,
        issue=issue_payload,
    )


def handle_issue_complete(
    ctx: TransitionContext,
    *,
    actor: Any,
    issue_id: str,
    fixed_in_release: str | None = None,
    **_kwargs: Any,
) -> dict[str, Any]:
    parsed_actor, err = _parse_actor(ctx, actor)
    if err is not None:
        return err
    assert parsed_actor is not None
    if reject := _reject_human_only(ctx, parsed_actor, "issue_complete"):
        return reject
    parsed_uuid, id_err = _parse_issue_id(issue_id)
    if id_err is not None:
        return id_err
    assert parsed_uuid is not None
    revision, dirty, dirty_reason = _plan_snapshot(ctx)
    try:
        with uow_scope() as session:
            service = IssuesService(session)
            issue = service.complete(parsed_uuid, fixed_in_release=fixed_in_release)
            issue_payload = issue_to_dict(issue)
    except RuntimeError as exc:
        if "DATABASE_URL" in str(exc):
            return _issues_unavailable_error(exc)
        raise
    except OperationalError as exc:
        return _issues_unavailable_error(exc)
    except ReleaseNotFoundError as exc:
        return issues_error_response(str(exc), code="release_not_found")
    except IssuesError as exc:
        return _issues_domain_error(exc)
    return issue_mutation_response(
        revision=revision,
        dirty=dirty,
        dirty_reason=dirty_reason,
        issue=issue_payload,
    )


HANDLERS: dict[str, Any] = {
    name: _register_handler(name, handler)
    for name, handler in {
        "orient": handle_orient,
        "arm_dispatch": handle_arm_dispatch,
        "start_slice": handle_start_slice,
        "complete_slice": handle_complete_slice,
        "fail_fast": handle_fail_fast,
        "propose_gate": handle_propose_gate,
        "resolve_gate": handle_resolve_gate,
        "pitch_upsert": handle_pitch_upsert,
        "pitch_mark_shaped": handle_pitch_mark_shaped,
        "pitch_reorder": handle_pitch_reorder,
        "patch_pitch": handle_patch_pitch,
        "backlog_upsert": handle_backlog_upsert,
        "unblock": handle_unblock,
        "fix_tree": handle_fix_tree,
        "adr_list": handle_adr_list,
        "adr_get": handle_adr_get,
        "issue_create": handle_issue_create,
        "issue_list": handle_issue_list,
        "issue_get": handle_issue_get,
        "issue_accept": handle_issue_accept,
        "issue_complete": handle_issue_complete,
    }.items()
}


# Re-export UoW-wrapped handlers for tests and direct imports.
handle_orient = HANDLERS["orient"]
handle_arm_dispatch = HANDLERS["arm_dispatch"]
handle_start_slice = HANDLERS["start_slice"]
handle_complete_slice = HANDLERS["complete_slice"]
handle_fail_fast = HANDLERS["fail_fast"]
handle_propose_gate = HANDLERS["propose_gate"]
handle_resolve_gate = HANDLERS["resolve_gate"]
handle_pitch_upsert = HANDLERS["pitch_upsert"]
handle_pitch_mark_shaped = HANDLERS["pitch_mark_shaped"]
handle_pitch_reorder = HANDLERS["pitch_reorder"]
handle_patch_pitch = HANDLERS["patch_pitch"]
handle_backlog_upsert = HANDLERS["backlog_upsert"]
handle_unblock = HANDLERS["unblock"]
handle_fix_tree = HANDLERS["fix_tree"]
handle_adr_list = HANDLERS["adr_list"]
handle_adr_get = HANDLERS["adr_get"]
handle_issue_create = HANDLERS["issue_create"]
handle_issue_list = HANDLERS["issue_list"]
handle_issue_get = HANDLERS["issue_get"]
handle_issue_accept = HANDLERS["issue_accept"]
handle_issue_complete = HANDLERS["issue_complete"]


def dispatch_tool(ctx: TransitionContext, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    handler = HANDLERS.get(name)
    if handler is None:

        def _unknown_tool(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
            return _facade_reject(_ctx, f"unknown tool: {name}")

        unknown_handler = with_request_context(with_instrumentation(name, _unknown_tool))
        if get_settings().database_url is not None:
            with uow_scope():
                return unknown_handler(ctx, **arguments)
        return unknown_handler(ctx, **arguments)
    return handler(ctx, **arguments)
