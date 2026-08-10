"""Round-trip serialization tests for SOR artifact models."""

from datetime import UTC, datetime

from circleai.models import (
    Actor,
    AdrDocument,
    AdrStatus,
    Approval,
    ApprovalDraft,
    ApprovalKind,
    ApprovalStatus,
    BetResolution,
    DecisionEntry,
    DirtyReason,
    DirtyState,
    DispatchControl,
    DispatchState,
    Manifest,
    ManifestIndexes,
    Pitch,
    PitchDocument,
    PitchState,
    Plan,
    SessionClaim,
    SliceRecord,
    SliceState,
    WorkOrder,
    WorkOrderAction,
    dump_adr_document,
    dump_approval,
    dump_decision_entry,
    dump_manifest,
    dump_pitch_document,
    dump_plan,
    load_adr_document,
    load_approval,
    load_decision_entry,
    load_manifest,
    load_pitch_document,
    load_plan,
)
from circleai.models.enums import RejectionCode
from circleai.models.envelopes import RejectionEnvelope, SuccessEnvelope
from circleai.models.plan import BetMetadata


def test_manifest_json_roundtrip() -> None:
    manifest = Manifest(
        revision=3,
        last_sor_sha="abc123",
        content_hashes={"plan.json": "deadbeef", "manifest.json": "cafebabe"},
        indexes=ManifestIndexes(
            pitch_ids=["p1"],
            approval_ids=["a1"],
            adr_ids=["adr1"],
            decision_ids=["d1"],
        ),
    )
    restored = load_manifest(dump_manifest(manifest))
    assert restored == manifest


def test_plan_json_roundtrip() -> None:
    now = datetime(2026, 8, 10, 12, 0, 0, tzinfo=UTC)
    plan = Plan(
        dirty=DirtyState.TRANSITION_PENDING,
        dirty_reason=DirtyReason.TRANSITION_FAILED,
        pitch_queue=["p1"],
        pitches={
            "p1": Pitch(
                state=PitchState.ACTIVE,
                queue_position=0,
                problem="Users cannot log in",
                approach="Add OAuth",
                rabbit_holes="Token refresh",
                no_gos="No SSO yet",
                done_when="Login works in staging",
                deps=["p0"],
                bet=BetMetadata(approved_at=now),
            )
        },
        dispatch=DispatchControl(
            state=DispatchState.AWAIT_DISPATCH,
            armed_slice_id=None,
        ),
        slices={
            "s1": SliceRecord(
                state=SliceState.OPEN,
                title="Wire OAuth callback",
                done_when="Callback route merged",
                path_hints=["src/auth/"],
                backlog_position=0,
            )
        },
        backlog_order=["s1"],
        session_claim=SessionClaim(
            slice_id="s1",
            holder="session-abc",
            claimed_at=now,
            expires_at=datetime(2026, 8, 10, 16, 0, 0, tzinfo=UTC),
        ),
        approvals_index=["ap1"],
        adrs_index=["adr1"],
        recovery={"steps": ["retry commit"]},
    )
    restored = load_plan(dump_plan(plan))
    assert restored == plan


def test_approval_json_roundtrip() -> None:
    now = datetime(2026, 8, 10, 12, 0, 0, tzinfo=UTC)
    approval = Approval(
        id="ap1",
        kind=ApprovalKind.BET,
        status=ApprovalStatus.APPROVED,
        target_pitch_id="p1",
        outcome=BetResolution.APPROVE,
        draft=None,
        proposed_at=now,
        resolved_at=now,
        proposer_actor=Actor.AGENT,
    )
    restored = load_approval(dump_approval(approval))
    assert restored == approval


def test_approval_with_adr_draft_roundtrip() -> None:
    approval = Approval(
        id="ap2",
        kind=ApprovalKind.ADR_CREATE,
        status=ApprovalStatus.PENDING,
        draft=ApprovalDraft(
            title="Use Postgres for issues",
            context="Need non-SOR issue tracking",
            decision="Use Postgres schema circleai",
            consequences="Requires DATABASE_URL",
            applies_to=["issues"],
        ),
        proposer_actor=Actor.AGENT,
    )
    restored = load_approval(dump_approval(approval))
    assert restored == approval


def test_pitch_document_markdown_roundtrip() -> None:
    doc = PitchDocument(
        id="p1",
        state=PitchState.SHAPED,
        queue_position=1,
        deps=["p0"],
        problem="Slow builds",
        approach="Cache dependencies",
        rabbit_holes="Cache invalidation",
        no_gos="No remote cache yet",
        done_when="CI under 5 minutes",
    )
    restored = load_pitch_document(dump_pitch_document(doc))
    assert restored == doc


def test_adr_document_markdown_roundtrip() -> None:
    doc = AdrDocument(
        id="adr1",
        status=AdrStatus.ACCEPTED,
        title="Git-native SOR",
        context="Plan state must be reviewable",
        decision="Store RepoPlan under .circleai/",
        consequences="Dual-write on transitions",
        supersedes=None,
        applies_to=["plan_integrity"],
    )
    restored = load_adr_document(dump_adr_document(doc))
    assert restored == doc


def test_decision_entry_markdown_roundtrip() -> None:
    entry = DecisionEntry(
        id="d1",
        event_type="arm_dispatch",
        at=datetime(2026, 8, 10, 12, 0, 0, tzinfo=UTC),
        body="Human armed slice s1 for active bet.",
        payload={"slice_id": "s1", "pitch_id": "p1"},
    )
    restored = load_decision_entry(dump_decision_entry(entry))
    assert restored == entry


def test_work_order_and_envelopes_json_roundtrip() -> None:
    work_order = WorkOrder(
        revision=2,
        dirty=DirtyState.CONFLICT,
        dirty_reason=DirtyReason.STALE_REVISION,
        action=WorkOrderAction.ORIENT_RELOAD,
        args={"expected_revision": 1},
        rationale="Revision mismatch",
        warnings=["unpushed_commits"],
        recovery=["orient_reload"],
    )
    success = SuccessEnvelope(
        revision=2,
        dirty=DirtyState.CLEAN,
        work_order=work_order,
    )
    rejection = RejectionEnvelope(
        code=RejectionCode.REVISION_MISMATCH,
        message="expected revision 1, got 2",
        actor=Actor.AGENT,
        revision=2,
        dirty=DirtyState.CONFLICT,
        dirty_reason=DirtyReason.STALE_REVISION,
        work_order=work_order,
    )
    success_payload = success.model_dump(mode="json")
    rejection_payload = rejection.model_dump(mode="json")
    assert SuccessEnvelope.model_validate(success_payload) == success
    assert RejectionEnvelope.model_validate(rejection_payload) == rejection
