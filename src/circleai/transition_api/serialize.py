"""JSON-safe serialization for TransitionApi responses (C11)."""

from __future__ import annotations

from typing import Any

from circleai.issues.models import Issue
from circleai.issues.status import derived_status
from circleai.knowledge.service import AdrSummary
from circleai.models.adr_doc import AdrDocument
from circleai.models.envelopes import RejectionEnvelope, SuccessEnvelope
from circleai.models.work_order import WorkOrder


def work_order_to_dict(work_order: WorkOrder | None) -> dict[str, Any] | None:
    if work_order is None:
        return None
    return work_order.model_dump(mode="json")


def envelope_to_dict(envelope: SuccessEnvelope | RejectionEnvelope) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ok": envelope.ok,
        "revision": envelope.revision,
        "dirty": envelope.dirty.value if envelope.dirty is not None else None,
        "dirty_reason": (
            envelope.dirty_reason.value if envelope.dirty_reason is not None else None
        ),
        "work_order": work_order_to_dict(envelope.work_order),
    }
    if isinstance(envelope, SuccessEnvelope):
        if envelope.file_bundle is not None:
            payload["file_bundle"] = [
                entry.model_dump(mode="json") for entry in envelope.file_bundle
            ]
        if envelope.bundle_hash is not None:
            payload["bundle_hash"] = envelope.bundle_hash
        if envelope.apply_mode is not None:
            payload["apply_mode"] = envelope.apply_mode.value
        if envelope.pending_apply:
            payload["pending_apply"] = True
        if envelope.commit_reminder is not None:
            payload["commit_reminder"] = envelope.commit_reminder
        if envelope.suggested_commit_message is not None:
            payload["suggested_commit_message"] = envelope.suggested_commit_message
    if isinstance(envelope, RejectionEnvelope):
        payload["code"] = envelope.code.value
        payload["message"] = envelope.message
        if envelope.actor is not None:
            payload["actor"] = envelope.actor.value
    return payload


def adr_summary_to_dict(summary: AdrSummary) -> dict[str, Any]:
    return {
        "id": summary.id,
        "status": summary.status.value,
        "title": summary.title,
        "supersedes": summary.supersedes,
    }


def adr_document_to_dict(document: AdrDocument) -> dict[str, Any]:
    return document.model_dump(mode="json")


def adr_list_response(
    *,
    revision: int,
    dirty,
    dirty_reason,
    summaries: list[AdrSummary],
) -> dict[str, Any]:
    return {
        "ok": True,
        "revision": revision,
        "dirty": dirty.value,
        "dirty_reason": dirty_reason.value if dirty_reason is not None else None,
        "adrs": [adr_summary_to_dict(item) for item in summaries],
    }


def adr_get_response(
    *,
    revision: int,
    dirty,
    dirty_reason,
    document: AdrDocument | None,
) -> dict[str, Any]:
    return {
        "ok": True,
        "revision": revision,
        "dirty": dirty.value,
        "dirty_reason": dirty_reason.value if dirty_reason is not None else None,
        "adr": adr_document_to_dict(document) if document is not None else None,
    }


def issue_to_dict(issue: Issue) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": str(issue.id),
        "type": issue.type_code,
        "status": derived_status(issue).value,
        "title": issue.title,
        "description": issue.description,
        "requested_at": issue.requested_at.isoformat(),
        "accepted_at": issue.accepted_at.isoformat() if issue.accepted_at is not None else None,
        "completed_at": issue.completed_at.isoformat() if issue.completed_at is not None else None,
    }
    if issue.reporter_actor is not None:
        payload["reporter_actor"] = issue.reporter_actor
    if issue.reporter_session_id is not None:
        payload["reporter_session_id"] = issue.reporter_session_id
    if issue.target_release is not None:
        payload["target_release"] = issue.target_release.version
    if issue.fixed_in_release is not None:
        payload["fixed_in_release"] = issue.fixed_in_release.version
    return payload


def _issue_plan_fields(*, revision: int, dirty, dirty_reason) -> dict[str, Any]:
    return {
        "revision": revision,
        "dirty": dirty.value,
        "dirty_reason": dirty_reason.value if dirty_reason is not None else None,
    }


def issue_list_response(
    *,
    revision: int,
    dirty,
    dirty_reason,
    issues: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "ok": True,
        **_issue_plan_fields(revision=revision, dirty=dirty, dirty_reason=dirty_reason),
        "issues": issues,
    }


def issue_get_response(
    *,
    revision: int,
    dirty,
    dirty_reason,
    issue: dict[str, Any] | None,
) -> dict[str, Any]:
    return {
        "ok": True,
        **_issue_plan_fields(revision=revision, dirty=dirty, dirty_reason=dirty_reason),
        "issue": issue,
    }


def issue_mutation_response(
    *,
    revision: int,
    dirty,
    dirty_reason,
    issue: dict[str, Any],
) -> dict[str, Any]:
    return {
        "ok": True,
        **_issue_plan_fields(revision=revision, dirty=dirty, dirty_reason=dirty_reason),
        "issue": issue,
    }


def issues_error_response(message: str, *, code: str) -> dict[str, Any]:
    return {
        "ok": False,
        "code": code,
        "message": message,
    }
