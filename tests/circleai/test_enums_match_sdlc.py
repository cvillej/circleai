"""Assert CircleAI enums match SDLC closed sets."""

from circleai.models.enums import (
    Actor,
    AdrStatus,
    ApprovalKind,
    ApprovalStatus,
    BetResolution,
    DecisionEventType,
    DirtyReason,
    DirtyState,
    DispatchState,
    FailFastSubtype,
    GateResolution,
    PitchState,
    RejectionCode,
    SliceState,
    WorkOrderAction,
)

SDLC_WORK_ORDER_ACTIONS = {
    "orient_reload",
    "retry_transition",
    "fix_tree",
    "reclaim_or_abandon",
    "complete_slice",
    "fail_fast",
    "start_slice",
    "arm_dispatch",
    "await_dispatch",
    "wait_for_approval",
    "fill_gap",
    "ready_to_ship",
    "needs_replan",
    "propose_gate",
    "pitch_upsert",
    "pitch_mark_shaped",
    "pitch_reorder",
    "patch_pitch",
    "backlog_upsert",
    "adr_list",
    "adr_get",
    "unblock",
    "idle",
}


def test_work_order_actions_match_sdlc() -> None:
    assert {member.value for member in WorkOrderAction} == SDLC_WORK_ORDER_ACTIONS


def test_approval_kinds_match_sdlc() -> None:
    assert {member.value for member in ApprovalKind} == {
        "bet",
        "ship",
        "cut",
        "adr_create",
        "adr_deprecate",
        "adr_supersede",
    }


def test_bet_resolutions_match_sdlc() -> None:
    assert {member.value for member in BetResolution} == {"approve", "pass", "reshape"}


def test_gate_resolutions_match_sdlc() -> None:
    assert {member.value for member in GateResolution} == {"approve", "reject"}


def test_dirty_states_match_sdlc() -> None:
    assert {member.value for member in DirtyState} == {
        "clean",
        "draft_local",
        "transition_pending",
        "conflict",
    }


def test_dirty_reasons_match_sdlc() -> None:
    assert {member.value for member in DirtyReason} == {
        "stale_revision",
        "merge_conflict",
        "transition_failed",
        "apply_failed",
    }


def test_pitch_states_match_sdlc() -> None:
    assert {member.value for member in PitchState} == {
        "intent",
        "shaped",
        "active",
        "shipped",
        "cut",
    }


def test_slice_states_match_sdlc() -> None:
    assert {member.value for member in SliceState} == {
        "open",
        "claimed",
        "done",
        "cut",
        "blocked",
        "abandoned",
        "superseded",
    }


def test_dispatch_states_match_sdlc() -> None:
    assert {member.value for member in DispatchState} == {
        "idle_no_bet",
        "await_dispatch",
        "dispatch_armed",
        "session_active",
        "empty_backlog_fill_gap",
        "empty_backlog_ready_to_ship",
        "empty_backlog_needs_replan",
    }


def test_actors_match_sdlc() -> None:
    assert {member.value for member in Actor} == {"human", "agent"}


def test_approval_statuses_match_sdlc() -> None:
    assert {member.value for member in ApprovalStatus} == {"pending", "approved", "rejected"}


def test_adr_statuses_match_sdlc() -> None:
    assert {member.value for member in AdrStatus} == {"accepted", "deprecated", "superseded"}


def test_fail_fast_subtypes_match_sdlc() -> None:
    assert {member.value for member in FailFastSubtype} == {
        "abandon_claim",
        "split_slice",
        "blocked",
        "replan_bet",
        "reshape_active",
    }


SDLC_DECISION_EVENT_TYPES = {
    "propose_gate",
    "resolve_gate",
    "arm_dispatch",
    "abandon_claim",
    "split_slice",
    "blocked",
    "unblock",
    "replan_bet",
    "reshape_active",
    "gap_fill_backlog_change",
    "pitch_reorder_next_bet",
    "no_go_clarification",
    "reclaim",
    "escape_hatch_repair",
}


def test_decision_event_types_match_sdlc() -> None:
    assert {member.value for member in DecisionEventType} == SDLC_DECISION_EVENT_TYPES


def test_rejection_codes_include_contract_minimum() -> None:
    assert {member.value for member in RejectionCode} >= {
        "illegal_actor",
        "guard_failed",
        "revision_mismatch",
        "sor_commit_failed",
    }
