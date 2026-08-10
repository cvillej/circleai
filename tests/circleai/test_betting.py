"""Tests for Betting pitch queue and pitch machine (C05)."""

from __future__ import annotations

from pathlib import Path

import pytest

from circleai.betting import (
    PitchFields,
    ReplanBetFields,
    head_eligible_shaped_pitch_id,
    patch_pitch,
    pitch_mark_shaped,
    pitch_reorder,
    pitch_upsert,
    replan_bet,
)
from circleai.git_sor.paths import pitch_path
from circleai.models import DirtyState, PitchState, RejectionCode
from circleai.models.enums import DecisionEventType, DispatchState
from circleai.models.plan import BetMetadata, Pitch
from circleai.plan_integrity import PlanIntegrity
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import (
    commit_readme,
    finish,
    finish_envelope,
    integrity_with_store,
    rehydrate_store,
    seed_sor,
    write_tree_legacy,
)


def _finish(repo: Path, store: WorkspaceStore, result):
    finish_envelope(repo, store, result)
    return result


def _full_pitch_fields() -> PitchFields:
    return PitchFields(
        problem="Users cannot log in",
        approach="Add OAuth",
        rabbit_holes="Third-party rate limits",
        no_gos="No social login",
        done_when="Login works in staging",
    )


def test_pitch_upsert_create_soft_draft_applies_bundle(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    commit_readme(temp_git_repo)
    integrity = integrity_with_store(temp_git_repo, workspace_store)

    result = _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(
            integrity,
            pitch_id="p1",
            queue_position=0,
            fields=PitchFields(problem="Draft pitch"),
        ),
    )

    assert result.ok is True
    assert result.dirty == DirtyState.DRAFT_LOCAL
    assert result.revision == 0

    bundle = integrity._load_bundle()
    assert "p1" in bundle.plan.pitches
    assert bundle.plan.pitches["p1"].state == PitchState.INTENT
    assert "p1" in bundle.pitches
    assert bundle.plan.pitch_queue == ["p1"]
    assert pitch_path(temp_git_repo, "p1").is_file()


def test_pitch_upsert_requires_queue_position_on_create(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)

    result = pitch_upsert(integrity, pitch_id="p1")

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED


def test_pitch_mark_shaped_happy_path(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(
            integrity,
            pitch_id="p1",
            queue_position=0,
            fields=_full_pitch_fields(),
        ),
    )

    result = _finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(integrity, pitch_id="p1", expected_revision=1),
    )

    assert result.ok is True
    assert result.revision == 2
    assert result.dirty == DirtyState.CLEAN

    bundle = integrity._load_bundle()
    pitch = bundle.plan.pitches["p1"]
    assert pitch.state == PitchState.SHAPED
    assert pitch.bet is None
    assert bundle.plan.dispatch.state == DispatchState.IDLE_NO_BET


def test_pitch_mark_shaped_missing_fields_rejects(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(
            integrity,
            pitch_id="p1",
            queue_position=0,
            fields=PitchFields(problem="Only problem"),
        ),
    )

    result = pitch_mark_shaped(integrity, pitch_id="p1", expected_revision=1)

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "missing required shaped fields" in result.message


def test_pitch_reorder_changes_next_bet_durable_with_decision_log(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    for pitch_id, problem in (("p1", "First"), ("p2", "Second")):
        fields = _full_pitch_fields()
        fields.problem = problem
        _finish(
            temp_git_repo,
            workspace_store,
            pitch_upsert(
                integrity,
                pitch_id=pitch_id,
                queue_position=0 if pitch_id == "p1" else 1,
                fields=fields,
            ),
        )
        _finish(
            temp_git_repo,
            workspace_store,
            pitch_mark_shaped(
                integrity,
                pitch_id=pitch_id,
                expected_revision=integrity._load_bundle().manifest.revision,
            ),
        )

    bundle = integrity._load_bundle()
    assert head_eligible_shaped_pitch_id(bundle.plan) == "p1"

    result = _finish(
        temp_git_repo,
        workspace_store,
        pitch_reorder(
            integrity,
            ordered_ids=["p2", "p1"],
            expected_revision=bundle.manifest.revision,
        ),
    )

    assert result.ok is True
    assert result.revision == bundle.manifest.revision + 1

    reloaded = integrity._load_bundle()
    assert reloaded.plan.pitch_queue == ["p2", "p1"]
    assert head_eligible_shaped_pitch_id(reloaded.plan) == "p2"
    assert any(
        entry.event_type == DecisionEventType.PITCH_REORDER_NEXT_BET.value
        for entry in reloaded.decisions.values()
    )


def test_pitch_reorder_without_next_bet_change_is_soft_draft(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(
            integrity,
            pitch_id="p1",
            queue_position=0,
            fields=_full_pitch_fields(),
        ),
    )
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(integrity, pitch_id="p1", expected_revision=1),
    )

    bundle = integrity._load_bundle()
    revision = bundle.manifest.revision

    result = _finish(
        temp_git_repo,
        workspace_store,
        pitch_reorder(integrity, ordered_ids=["p1"]),
    )

    assert result.ok is True
    assert result.dirty == DirtyState.DRAFT_LOCAL
    assert result.revision == revision


def test_head_eligible_skips_unshipped_deps(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(
            integrity,
            pitch_id="dep",
            queue_position=0,
            fields=_full_pitch_fields(),
        ),
    )
    p1_fields = _full_pitch_fields()
    p1_fields.deps = ["dep"]
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(
            integrity,
            pitch_id="p1",
            queue_position=1,
            fields=p1_fields,
        ),
    )
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(integrity, pitch_id="dep", expected_revision=1),
    )
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(integrity, pitch_id="p1", expected_revision=2),
    )

    bundle = integrity._load_bundle()
    assert head_eligible_shaped_pitch_id(bundle.plan) == "dep"

    bundle.plan.pitches["dep"].state = PitchState.SHIPPED
    assert head_eligible_shaped_pitch_id(bundle.plan) == "p1"


def test_head_eligible_none_when_active_present(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(integrity, pitch_id="p1", queue_position=0, fields=_full_pitch_fields()),
    )
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(integrity, pitch_id="p1", expected_revision=1),
    )

    bundle = integrity._load_bundle()
    bundle.plan.pitches["p1"].state = PitchState.ACTIVE
    bundle.plan.pitches["p1"].bet = BetMetadata()

    assert head_eligible_shaped_pitch_id(bundle.plan) is None


def test_patch_shaped_ok(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(integrity, pitch_id="p1", queue_position=0, fields=_full_pitch_fields()),
    )
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(integrity, pitch_id="p1", expected_revision=1),
    )

    result = _finish(
        temp_git_repo,
        workspace_store,
        patch_pitch(integrity, pitch_id="p1", field="approach", value="OAuth + SAML"),
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.pitches["p1"].approach == "OAuth + SAML"


def test_patch_active_approach_rejected(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(integrity, pitch_id="p1", queue_position=0, fields=_full_pitch_fields()),
    )
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(integrity, pitch_id="p1", expected_revision=1),
    )

    bundle = integrity._load_bundle()
    bundle.plan.pitches["p1"].state = PitchState.ACTIVE
    write_tree_legacy(temp_git_repo, bundle)
    rehydrate_store(temp_git_repo, workspace_store)

    result = patch_pitch(integrity, pitch_id="p1", field="approach", value="New approach")

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "replan_bet" in result.message


def test_replan_bet_succeeds_on_active(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(integrity, pitch_id="p1", queue_position=0, fields=_full_pitch_fields()),
    )
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_mark_shaped(integrity, pitch_id="p1", expected_revision=1),
    )

    bundle = integrity._load_bundle()
    bundle.plan.pitches["p1"].state = PitchState.ACTIVE
    bundle.plan.dispatch.state = DispatchState.DISPATCH_ARMED
    bundle.plan.dispatch.armed_slice_id = "s1"
    write_tree_legacy(temp_git_repo, bundle)
    rehydrate_store(temp_git_repo, workspace_store)

    revision = bundle.manifest.revision
    result = _finish(
        temp_git_repo,
        workspace_store,
        replan_bet(
            integrity,
            pitch_id="p1",
            expected_revision=revision,
            fields=ReplanBetFields(approach="Revised approach", done_when="Shipped to prod"),
        ),
    )

    assert result.ok is True
    reloaded = integrity._load_bundle()
    assert reloaded.plan.pitches["p1"].approach == "Revised approach"
    assert reloaded.plan.pitches["p1"].state == PitchState.ACTIVE
    assert reloaded.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    assert reloaded.plan.dispatch.armed_slice_id is None
    assert any(
        entry.event_type == DecisionEventType.REPLAN_BET.value
        for entry in reloaded.decisions.values()
    )


def test_illegal_silent_abandon_rejected(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    integrity = seed_sor(temp_git_repo, workspace_store)
    _finish(
        temp_git_repo,
        workspace_store,
        pitch_upsert(integrity, pitch_id="p1", queue_position=0, fields=_full_pitch_fields()),
    )

    bundle = integrity._load_bundle()
    bundle.plan.pitches["p1"].state = PitchState.ACTIVE
    write_tree_legacy(temp_git_repo, bundle)
    rehydrate_store(temp_git_repo, workspace_store)

    result = pitch_upsert(
        integrity,
        pitch_id="p1",
        fields=PitchFields(problem="Try to rewrite active"),
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert "active" in result.message


def test_reject_silent_abandon_guard() -> None:
    from circleai.betting.errors import BettingGuardError
    from circleai.betting.guards import reject_silent_abandon
    from circleai.models.plan import Pitch

    pitch = Pitch(state=PitchState.ACTIVE, queue_position=0)
    with pytest.raises(BettingGuardError, match="silently abandon"):
        reject_silent_abandon(pitch, new_state=PitchState.INTENT)
