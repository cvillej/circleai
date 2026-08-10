"""Approval dual-write helpers shared across consent and execution."""

from __future__ import annotations

from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.approval import Approval


def sync_approval_to_bundle(bundle: RepoPlanBundle, approval: Approval) -> None:
    """Dual-write an Approval into ``bundle.approvals`` and ``plan.approvals_index``."""
    bundle.approvals[approval.id] = approval
    if approval.id not in bundle.plan.approvals_index:
        bundle.plan.approvals_index.append(approval.id)
