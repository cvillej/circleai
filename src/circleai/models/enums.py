"""Closed SDLC enums for CircleAI RepoPlan (normative: docs/circleai-sdlc.md)."""

from enum import StrEnum


class Actor(StrEnum):
    HUMAN = "human"
    AGENT = "agent"


class DirtyState(StrEnum):
    CLEAN = "clean"
    DRAFT_LOCAL = "draft_local"
    TRANSITION_PENDING = "transition_pending"
    CONFLICT = "conflict"


class DirtyReason(StrEnum):
    STALE_REVISION = "stale_revision"
    MERGE_CONFLICT = "merge_conflict"
    TRANSITION_FAILED = "transition_failed"
    APPLY_FAILED = "apply_failed"


class PitchState(StrEnum):
    INTENT = "intent"
    SHAPED = "shaped"
    ACTIVE = "active"
    SHIPPED = "shipped"
    CUT = "cut"


class DispatchState(StrEnum):
    IDLE_NO_BET = "idle_no_bet"
    AWAIT_DISPATCH = "await_dispatch"
    DISPATCH_ARMED = "dispatch_armed"
    SESSION_ACTIVE = "session_active"
    EMPTY_BACKLOG_FILL_GAP = "empty_backlog_fill_gap"
    EMPTY_BACKLOG_READY_TO_SHIP = "empty_backlog_ready_to_ship"
    EMPTY_BACKLOG_NEEDS_REPLAN = "empty_backlog_needs_replan"


class SliceState(StrEnum):
    OPEN = "open"
    CLAIMED = "claimed"
    DONE = "done"
    CUT = "cut"
    BLOCKED = "blocked"
    ABANDONED = "abandoned"
    SUPERSEDED = "superseded"


class ApprovalKind(StrEnum):
    BET = "bet"
    SHIP = "ship"
    CUT = "cut"
    ADR_CREATE = "adr_create"
    ADR_DEPRECATE = "adr_deprecate"
    ADR_SUPERSEDE = "adr_supersede"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class BetResolution(StrEnum):
    APPROVE = "approve"
    PASS = "pass"
    RESHAPE = "reshape"


class GateResolution(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class AdrStatus(StrEnum):
    ACCEPTED = "accepted"
    DEPRECATED = "deprecated"
    SUPERSEDED = "superseded"


class FailFastSubtype(StrEnum):
    ABANDON_CLAIM = "abandon_claim"
    SPLIT_SLICE = "split_slice"
    BLOCKED = "blocked"
    REPLAN_BET = "replan_bet"
    RESHAPE_ACTIVE = "reshape_active"


class DecisionEventType(StrEnum):
    """Closed catalog of SDLC-required decision log event types."""

    PROPOSE_GATE = "propose_gate"
    RESOLVE_GATE = "resolve_gate"
    ARM_DISPATCH = "arm_dispatch"
    ABANDON_CLAIM = "abandon_claim"
    SPLIT_SLICE = "split_slice"
    BLOCKED = "blocked"
    UNBLOCK = "unblock"
    REPLAN_BET = "replan_bet"
    RESHAPE_ACTIVE = "reshape_active"
    GAP_FILL_BACKLOG_CHANGE = "gap_fill_backlog_change"
    PITCH_REORDER_NEXT_BET = "pitch_reorder_next_bet"
    NO_GO_CLARIFICATION = "no_go_clarification"
    RECLAIM = "reclaim"
    ESCAPE_HATCH_REPAIR = "escape_hatch_repair"


class WorkOrderAction(StrEnum):
    ORIENT_RELOAD = "orient_reload"
    RETRY_TRANSITION = "retry_transition"
    FIX_TREE = "fix_tree"
    RECLAIM_OR_ABANDON = "reclaim_or_abandon"
    COMPLETE_SLICE = "complete_slice"
    FAIL_FAST = "fail_fast"
    START_SLICE = "start_slice"
    ARM_DISPATCH = "arm_dispatch"
    AWAIT_DISPATCH = "await_dispatch"
    WAIT_FOR_APPROVAL = "wait_for_approval"
    FILL_GAP = "fill_gap"
    READY_TO_SHIP = "ready_to_ship"
    NEEDS_REPLAN = "needs_replan"
    PROPOSE_GATE = "propose_gate"
    PITCH_UPSERT = "pitch_upsert"
    PITCH_MARK_SHAPED = "pitch_mark_shaped"
    PITCH_REORDER = "pitch_reorder"
    PATCH_PITCH = "patch_pitch"
    BACKLOG_UPSERT = "backlog_upsert"
    ADR_LIST = "adr_list"
    ADR_GET = "adr_get"
    UNBLOCK = "unblock"
    IDLE = "idle"


class RejectionCode(StrEnum):
    ILLEGAL_ACTOR = "illegal_actor"
    GUARD_FAILED = "guard_failed"
    REVISION_MISMATCH = "revision_mismatch"
    SOR_COMMIT_FAILED = "sor_commit_failed"
