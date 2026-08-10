"""JSON-safe serialization for TransitionApi responses (C11)."""

from __future__ import annotations

from typing import Any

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
