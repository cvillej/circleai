"""Tests for Shape Up → CircleAI migration (C16)."""

from __future__ import annotations

from pathlib import Path

import pytest

from circleai.betting.sync import active_pitch_id
from circleai.git_sor import GitSorAdapter
from circleai.migration.shapeup_dump import load_shapeup_snapshot
from circleai.migration.shapeup_to_circleai import migrate_shapeup_snapshot
from circleai.models.enums import DispatchState, PitchState, SliceState, WorkOrderAction
from circleai.orientation import orient
from circleai.workspace.store import WorkspaceStore


@pytest.fixture
def backup_dump() -> Path:
    path = Path(__file__).resolve().parents[2] / "backup" / "circleai_20260809_191146.sql"
    if not path.is_file():
        pytest.skip(f"backup dump not found: {path}")
    return path


def test_load_shapeup_snapshot_parses_pitches(backup_dump: Path) -> None:
    snapshot = load_shapeup_snapshot(backup_dump)
    assert snapshot.pitch_id_by_external["P21"] == 153
    assert len(snapshot.pitches) >= 20


def test_migrate_p21_active_slice_978_open(backup_dump: Path) -> None:
    snapshot = load_shapeup_snapshot(backup_dump)
    bundle = migrate_shapeup_snapshot(snapshot)

    assert active_pitch_id(bundle.plan) == "P21"
    assert bundle.plan.pitches["P21"].state == PitchState.ACTIVE
    assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    assert bundle.plan.dispatch.armed_slice_id is None
    assert bundle.plan.session_claim is None

    assert bundle.plan.backlog_order == ["975", "976", "977", "978"]
    assert bundle.plan.slices["978"].state == SliceState.OPEN
    assert bundle.plan.slices["975"].state == SliceState.DONE
    assert bundle.plan.slices["976"].state == SliceState.DONE
    assert bundle.plan.slices["977"].state == SliceState.DONE


def test_migrate_shaped_conveyor_pitches(backup_dump: Path) -> None:
    snapshot = load_shapeup_snapshot(backup_dump)
    bundle = migrate_shapeup_snapshot(snapshot)

    assert bundle.plan.pitches["P22"].state == PitchState.SHAPED
    assert bundle.plan.pitches["P23"].state == PitchState.SHAPED
    assert bundle.plan.pitches["H3-vision"].state == PitchState.SHAPED
    assert bundle.plan.pitches["H3-barium"].state == PitchState.CUT

    assert "979" in bundle.plan.slices
    assert bundle.plan.slices["979"].state == SliceState.OPEN
    assert "983" in bundle.plan.slices


def test_migrate_drops_test_pitch(backup_dump: Path) -> None:
    snapshot = load_shapeup_snapshot(backup_dump)
    bundle = migrate_shapeup_snapshot(snapshot)
    assert "PT-activate" not in bundle.plan.pitches
    assert "PT-activate" not in bundle.plan.pitch_queue


def test_migrate_pitch_queue_head(backup_dump: Path) -> None:
    snapshot = load_shapeup_snapshot(backup_dump)
    bundle = migrate_shapeup_snapshot(snapshot)
    queue = bundle.plan.pitch_queue
    assert queue[0] == "P21"
    assert queue[1:4] == ["P22", "P23", "H3-vision"]
    assert queue.index("H3-barium") == len(queue) - 1


def test_migrate_bootstrap_decision(backup_dump: Path) -> None:
    snapshot = load_shapeup_snapshot(backup_dump)
    bundle = migrate_shapeup_snapshot(snapshot)
    assert "migrate-c16" in bundle.decisions
    assert bundle.decisions["migrate-c16"].event_type == "escape_hatch_repair"


def test_migrated_bundle_orient_await_dispatch(
    backup_dump: Path,
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    from sync_test_helpers import write_tree_legacy

    snapshot = load_shapeup_snapshot(backup_dump)
    bundle = migrate_shapeup_snapshot(snapshot)
    write_tree_legacy(temp_git_repo, bundle)

    result = orient(temp_git_repo, workspace_store=workspace_store)
    assert result.ok is True
    assert result.work_order is not None
    wo = result.work_order
    assert wo.action == WorkOrderAction.AWAIT_DISPATCH
    assert wo.pack.get("active_pitch_id") == "P21"
    open_slices = [
        sid
        for sid in bundle.plan.backlog_order
        if bundle.plan.slices[sid].state == SliceState.OPEN
    ]
    assert open_slices == ["978"]

    adapter = GitSorAdapter(repo_root=temp_git_repo)
    loaded = adapter.load()
    assert loaded.plan.pitches["P21"].state == PitchState.ACTIVE
