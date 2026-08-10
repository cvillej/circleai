"""Handler-level tests for TransitionApi (C11)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.models import DispatchState, RejectionCode, WorkOrderAction
from circleai.transition_api.handlers import (
    handle_arm_dispatch,
    handle_complete_slice,
    handle_orient,
    handle_resolve_gate,
    handle_start_slice,
)
from circleai.workspace.store import WorkspaceStore
from contract_helpers import (
    finish as finish_handler,
    product_commit,
    seed_active_pitch,
    seed_backlog,
    seed_sor,
)


@pytest.fixture
def workspace_store(db_session: Session) -> WorkspaceStore:
    return WorkspaceStore(db_session)


def test_orient_returns_work_order(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    ctx = seed_sor(temp_git_repo, workspace_store)

    result = handle_orient(ctx)

    assert result["ok"] is True
    assert result["revision"] == 1
    assert result["work_order"] is not None
    assert "action" in result["work_order"]


def test_arm_dispatch_rejects_agent(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    ctx = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(ctx, workspace_store)
    seed_backlog(ctx, workspace_store)

    result = handle_arm_dispatch(
        ctx,
        actor="agent",
        expected_revision=revision,
    )

    assert result["ok"] is False
    assert result["code"] == RejectionCode.ILLEGAL_ACTOR.value
    assert "human" in result["message"]


def test_resolve_gate_rejects_agent(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    ctx = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(ctx, workspace_store)

    result = handle_resolve_gate(
        ctx,
        actor="agent",
        expected_revision=revision,
        approval_id="missing",
        resolution="approve",
    )

    assert result["ok"] is False
    assert result["code"] == RejectionCode.ILLEGAL_ACTOR.value


def test_happy_path_arm_start_complete(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    ctx = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(ctx, workspace_store)
    seed_backlog(ctx, workspace_store)
    revision = ctx.integrity._load_bundle().manifest.revision

    arm_result = handle_arm_dispatch(
        ctx,
        actor="human",
        expected_revision=revision,
    )
    finish_handler(ctx, workspace_store, arm_result)
    assert arm_result["ok"] is True
    orient_after_arm = handle_orient(ctx)
    assert orient_after_arm["work_order"] is not None
    assert orient_after_arm["work_order"]["action"] == WorkOrderAction.START_SLICE.value
    revision = arm_result["revision"]

    start_result = handle_start_slice(
        ctx,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(ctx, workspace_store, start_result)
    assert start_result["ok"] is True
    assert start_result["work_order"] is not None
    revision = start_result["revision"]

    product_commit(temp_git_repo, "s1")
    complete_result = handle_complete_slice(
        ctx,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(ctx, workspace_store, complete_result)
    assert complete_result["ok"] is True
    orient_after_complete = handle_orient(ctx)
    assert orient_after_complete["work_order"] is not None
    assert orient_after_complete["work_order"]["action"] in {
        WorkOrderAction.AWAIT_DISPATCH.value,
        WorkOrderAction.READY_TO_SHIP.value,
        WorkOrderAction.FILL_GAP.value,
        WorkOrderAction.NEEDS_REPLAN.value,
    }

    bundle = ctx.integrity._load_bundle()
    assert bundle.plan.dispatch.state != DispatchState.DISPATCH_ARMED
    assert bundle.plan.slices["s1"].state.value == "done"


def test_mcp_server_import_and_help() -> None:
    from circleai.transition_api.server import get_server

    server = get_server()
    assert server is not None
    assert server.name == "circleai"


def test_circleai_mcp_help_exits_zero() -> None:
    result = subprocess.run(
        ["uv", "run", "circleai-mcp", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0
    assert "circleai-mcp" in result.stdout
