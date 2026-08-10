"""Handler-level tests for TransitionApi (C11)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import propose_gate, resolve_gate
from circleai.execution import SliceDef, backlog_upsert, suggested_trailer
from circleai.git_sor import GitSorAdapter
from circleai.models import Actor, ApprovalKind, BetResolution, DispatchState, RejectionCode, WorkOrderAction
from circleai.plan_integrity import PlanIntegrity
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import (
    handle_arm_dispatch,
    handle_complete_slice,
    handle_orient,
    handle_resolve_gate,
    handle_start_slice,
)


def _commit_readme(repo: Path) -> None:
    readme = repo / "README.md"
    readme.write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _ctx(repo: Path) -> TransitionContext:
    return TransitionContext.from_repo(repo)


def _seed_sor(repo: Path) -> TransitionContext:
    _commit_readme(repo)
    ctx = _ctx(repo)
    result = ctx.integrity.run_durable_mutator(
        action="seed",
        expected_revision=0,
        mutate=lambda _bundle: None,
    )
    assert result.ok is True
    return ctx


def _full_pitch_fields() -> PitchFields:
    return PitchFields(
        problem="Users cannot log in",
        approach="Add OAuth",
        rabbit_holes="Third-party rate limits",
        no_gos="No social login",
        done_when="Login works in staging",
    )


def _seed_active_pitch(ctx: TransitionContext, pitch_id: str = "p1") -> int:
    pitch_upsert(
        ctx.integrity,
        pitch_id=pitch_id,
        queue_position=0,
        fields=_full_pitch_fields(),
    )
    pitch_mark_shaped(ctx.integrity, pitch_id=pitch_id, expected_revision=1)
    revision = ctx.integrity._load_bundle().manifest.revision
    propose_gate(
        ctx.integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id=pitch_id,
    )
    revision = ctx.integrity._load_bundle().manifest.revision
    resolve_gate(
        ctx.integrity,
        approval_id="bet-1",
        resolution=BetResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )
    assert ctx.integrity._load_bundle().plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    return ctx.integrity._load_bundle().manifest.revision


def _seed_backlog(ctx: TransitionContext, slice_ids: list[str] | None = None) -> None:
    ids = slice_ids or ["s1"]
    backlog_upsert(
        ctx.integrity,
        slices={sid: SliceDef(title=f"Slice {sid}") for sid in ids},
        backlog_order=ids,
    )


def _product_commit(repo: Path, slice_id: str) -> None:
    src = repo / "src"
    src.mkdir(exist_ok=True)
    (src / "main.py").write_text("print('ok')\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/main.py"], cwd=repo, check=True, capture_output=True)
    trailer = suggested_trailer(slice_id)
    subprocess.run(
        ["git", "commit", "-m", f"implement slice\n\n{trailer}"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_orient_returns_work_order(temp_git_repo: Path) -> None:
    ctx = _seed_sor(temp_git_repo)

    result = handle_orient(ctx)

    assert result["ok"] is True
    assert result["revision"] == 1
    assert result["work_order"] is not None
    assert "action" in result["work_order"]


def test_arm_dispatch_rejects_agent(temp_git_repo: Path) -> None:
    ctx = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(ctx)
    _seed_backlog(ctx)

    result = handle_arm_dispatch(
        ctx,
        actor="agent",
        expected_revision=revision,
    )

    assert result["ok"] is False
    assert result["code"] == RejectionCode.ILLEGAL_ACTOR.value
    assert "human" in result["message"]


def test_resolve_gate_rejects_agent(temp_git_repo: Path) -> None:
    ctx = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(ctx)

    result = handle_resolve_gate(
        ctx,
        actor="agent",
        expected_revision=revision,
        approval_id="missing",
        resolution="approve",
    )

    assert result["ok"] is False
    assert result["code"] == RejectionCode.ILLEGAL_ACTOR.value


def test_happy_path_arm_start_complete(temp_git_repo: Path) -> None:
    ctx = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(ctx)
    _seed_backlog(ctx)
    revision = ctx.integrity._load_bundle().manifest.revision

    arm_result = handle_arm_dispatch(
        ctx,
        actor="human",
        expected_revision=revision,
    )
    assert arm_result["ok"] is True
    assert arm_result["work_order"] is not None
    assert arm_result["work_order"]["action"] == WorkOrderAction.START_SLICE.value
    revision = arm_result["revision"]

    start_result = handle_start_slice(
        ctx,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    assert start_result["ok"] is True
    assert start_result["work_order"] is not None
    revision = start_result["revision"]

    _product_commit(temp_git_repo, "s1")
    complete_result = handle_complete_slice(
        ctx,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    assert complete_result["ok"] is True
    assert complete_result["work_order"] is not None
    assert complete_result["work_order"]["action"] in {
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
