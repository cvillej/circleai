"""ADR registry and planning-consult reads (C09).

Registry writes happen only when Consent resolves an ADR gate with approve.
"""

from __future__ import annotations

from typing import Any

from circleai.consent.errors import ConsentGuardError
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.adr_doc import AdrDocument
from circleai.models.approval import Approval, ApprovalDraft
from circleai.models.enums import AdrStatus, ApprovalKind, GateResolution
from circleai.plan_integrity import PlanIntegrity


class AdrSummary:
    """Lightweight ADR projection for list/pack reads."""

    __slots__ = ("id", "status", "title", "supersedes")

    def __init__(
        self,
        *,
        id: str,
        status: AdrStatus,
        title: str,
        supersedes: str | None,
    ) -> None:
        self.id = id
        self.status = status
        self.title = title
        self.supersedes = supersedes


def sync_adr_to_bundle(bundle: RepoPlanBundle, adr_id: str, doc: AdrDocument) -> None:
    """Dual-write an ADR into ``bundle.adrs`` and ``plan.adrs_index``."""
    bundle.adrs[adr_id] = doc
    if adr_id not in bundle.plan.adrs_index:
        bundle.plan.adrs_index.append(adr_id)


def _normalize_draft(draft: ApprovalDraft | dict[str, Any] | None) -> ApprovalDraft:
    if draft is None:
        return ApprovalDraft()
    if isinstance(draft, ApprovalDraft):
        return draft
    return ApprovalDraft.model_validate(draft)


def _require_adr(bundle: RepoPlanBundle, adr_id: str) -> AdrDocument:
    doc = bundle.adrs.get(adr_id)
    if doc is None:
        msg = f"unknown adr: {adr_id}"
        raise ConsentGuardError(msg)
    return doc


def _draft_to_document(
    adr_id: str,
    draft: ApprovalDraft,
    *,
    status: AdrStatus,
    supersedes: str | None = None,
) -> AdrDocument:
    return AdrDocument(
        id=adr_id,
        status=status,
        title=draft.title,
        context=draft.context,
        decision=draft.decision,
        consequences=draft.consequences,
        supersedes=supersedes if supersedes is not None else draft.supersedes,
        applies_to=list(draft.applies_to),
    )


def apply_adr_resolve(
    bundle: RepoPlanBundle,
    *,
    approval: Approval,
    resolution: GateResolution,
) -> None:
    """Apply ADR registry effects after Consent marks the gate resolved."""
    if resolution == GateResolution.REJECT:
        return

    if approval.kind == ApprovalKind.ADR_CREATE:
        if approval.id in bundle.adrs:
            msg = f"adr id already exists: {approval.id}"
            raise ConsentGuardError(msg)
        draft = _normalize_draft(approval.draft)
        doc = _draft_to_document(approval.id, draft, status=AdrStatus.ACCEPTED)
        sync_adr_to_bundle(bundle, approval.id, doc)
        return

    if approval.kind == ApprovalKind.ADR_DEPRECATE:
        target_id = approval.target_adr_id
        if not target_id:
            msg = "adr_deprecate approval missing target_adr_id"
            raise ConsentGuardError(msg)
        doc = _require_adr(bundle, target_id)
        if doc.status != AdrStatus.ACCEPTED:
            msg = f"adr {target_id} must be accepted to deprecate; got {doc.status.value}"
            raise ConsentGuardError(msg)
        doc.status = AdrStatus.DEPRECATED
        sync_adr_to_bundle(bundle, target_id, doc)
        return

    if approval.kind == ApprovalKind.ADR_SUPERSEDE:
        target_id = approval.target_adr_id
        if not target_id:
            msg = "adr_supersede approval missing target_adr_id"
            raise ConsentGuardError(msg)
        prior = _require_adr(bundle, target_id)
        if prior.status != AdrStatus.ACCEPTED:
            msg = f"adr {target_id} must be accepted to supersede; got {prior.status.value}"
            raise ConsentGuardError(msg)
        if approval.id in bundle.adrs:
            msg = f"adr id already exists: {approval.id}"
            raise ConsentGuardError(msg)
        prior.status = AdrStatus.SUPERSEDED
        sync_adr_to_bundle(bundle, target_id, prior)
        draft = _normalize_draft(approval.draft)
        replacement = _draft_to_document(
            approval.id,
            draft,
            status=AdrStatus.ACCEPTED,
            supersedes=target_id,
        )
        sync_adr_to_bundle(bundle, approval.id, replacement)
        return

    msg = f"unsupported adr approval kind: {approval.kind.value}"
    raise ConsentGuardError(msg)


def _bundle_from(source: RepoPlanBundle | PlanIntegrity) -> RepoPlanBundle:
    if isinstance(source, PlanIntegrity):
        return source._load_bundle()
    return source


def adr_list(
    source: RepoPlanBundle | PlanIntegrity,
    *,
    status: AdrStatus | None = None,
) -> list[AdrSummary]:
    """List ADR summaries; optional filter by status."""
    bundle = _bundle_from(source)
    summaries: list[AdrSummary] = []
    for adr_id in sorted(bundle.adrs.keys()):
        doc = bundle.adrs[adr_id]
        if status is not None and doc.status != status:
            continue
        summaries.append(
            AdrSummary(
                id=adr_id,
                status=doc.status,
                title=doc.title,
                supersedes=doc.supersedes,
            )
        )
    return summaries


def adr_get(
    source: RepoPlanBundle | PlanIntegrity,
    adr_id: str,
) -> AdrDocument | None:
    """Return one ADR document, or ``None`` when unknown."""
    bundle = _bundle_from(source)
    return bundle.adrs.get(adr_id)


def pack_accepted_adrs(source: RepoPlanBundle | PlanIntegrity) -> list[AdrSummary]:
    """Accepted ADRs for Orientation pack projection."""
    return adr_list(source, status=AdrStatus.ACCEPTED)
