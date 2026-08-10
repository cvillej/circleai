"""In-memory dual-write bundle for RepoPlan SOR artifacts."""

from __future__ import annotations

from dataclasses import dataclass, field

from circleai.models.adr_doc import AdrDocument
from circleai.models.approval import Approval
from circleai.models.decision import DecisionEntry
from circleai.models.factory import empty_repo_plan
from circleai.models.manifest import Manifest
from circleai.models.pitch_doc import PitchDocument
from circleai.models.plan import Plan


@dataclass
class RepoPlanBundle:
    """All ``.circleai/`` artifacts needed for a dual-write round-trip."""

    manifest: Manifest
    plan: Plan
    pitches: dict[str, PitchDocument] = field(default_factory=dict)
    approvals: dict[str, Approval] = field(default_factory=dict)
    adrs: dict[str, AdrDocument] = field(default_factory=dict)
    decisions: dict[str, DecisionEntry] = field(default_factory=dict)

    @classmethod
    def empty(cls) -> RepoPlanBundle:
        manifest, plan = empty_repo_plan()
        return cls(manifest=manifest, plan=plan)
