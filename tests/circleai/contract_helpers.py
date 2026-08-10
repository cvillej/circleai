"""Shared harness for C14 contract tests — seed, mutate, and assert SDLC stories."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import propose_gate, resolve_gate
from circleai.dispatch import arm_dispatch
from circleai.execution import SliceDef, backlog_upsert, start_slice, suggested_trailer
from circleai.models import Actor, ApprovalKind, BetResolution, DispatchState, WorkOrderAction
from circleai.models.enums import PitchState
from circleai.plan_integrity import PlanIntegrity
from circleai.transition_api.context import TransitionContext


def commit_readme(repo: Path) -> None:
    readme = repo / "README.md"
    readme.write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def ctx(repo: Path) -> TransitionContext:
    return TransitionContext.from_repo(repo)


def seed_sor(repo: Path) -> TransitionContext:
    commit_readme(repo)
    context = ctx(repo)
    result = context.integrity.run_durable_mutator(
        action="seed",
        expected_revision=0,
        mutate=lambda _bundle: None,
    )
    assert result.ok is True
    return context


def full_pitch_fields() -> PitchFields:
    return PitchFields(
        problem="Users cannot log in",
        approach="Add OAuth",
        rabbit_holes="Third-party rate limits",
        no_gos="No social login",
        done_when="Login works in staging",
    )


def seed_shaped_pitch(context: TransitionContext, pitch_id: str = "p1") -> int:
    revision = context.integrity._load_bundle().manifest.revision
    pitch_upsert(
        context.integrity,
        pitch_id=pitch_id,
        queue_position=0,
        fields=full_pitch_fields(),
    )
    result = pitch_mark_shaped(context.integrity, pitch_id=pitch_id, expected_revision=revision)
    assert result.ok is True
    return context.integrity._load_bundle().manifest.revision


def propose_bet_gate(context: TransitionContext, *, approval_id: str = "bet-1", pitch_id: str = "p1") -> int:
    revision = context.integrity._load_bundle().manifest.revision
    result = propose_gate(
        context.integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id=approval_id,
        target_pitch_id=pitch_id,
    )
    assert result.ok is True
    return context.integrity._load_bundle().manifest.revision


def resolve_bet_gate(
    context: TransitionContext,
    *,
    approval_id: str = "bet-1",
    resolution: BetResolution = BetResolution.APPROVE,
    revision: int | None = None,
) -> dict[str, Any]:
    if revision is None:
        revision = context.integrity._load_bundle().manifest.revision
    from circleai.transition_api.handlers import handle_resolve_gate

    return handle_resolve_gate(
        context,
        actor="human",
        expected_revision=revision,
        approval_id=approval_id,
        resolution=resolution.value,
    )


def seed_active_pitch(context: TransitionContext, pitch_id: str = "p1") -> int:
    seed_shaped_pitch(context, pitch_id)
    propose_bet_gate(context, pitch_id=pitch_id)
    result = resolve_bet_gate(context, resolution=BetResolution.APPROVE)
    assert result["ok"] is True
    assert context.integrity._load_bundle().plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    return context.integrity._load_bundle().manifest.revision


def seed_backlog(context: TransitionContext, slice_ids: list[str] | None = None) -> None:
    ids = slice_ids or ["s1"]
    backlog_upsert(
        context.integrity,
        slices={sid: SliceDef(title=f"Slice {sid}") for sid in ids},
        backlog_order=ids,
    )


def arm(context: TransitionContext, revision: int, *, slice_id: str | None = None) -> int:
    result = arm_dispatch(
        context.integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
        slice_id=slice_id,
    )
    assert result.ok is True
    return context.integrity._load_bundle().manifest.revision


def start(context: TransitionContext, revision: int, *, slice_id: str = "s1", session_id: str = "agent-1") -> int:
    result = start_slice(
        context.integrity,
        slice_id=slice_id,
        session_id=session_id,
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert result.ok is True
    return context.integrity._load_bundle().manifest.revision


def product_commit(repo: Path, slice_id: str, *, message: str = "implement slice") -> str:
    src = repo / "src"
    src.mkdir(exist_ok=True)
    (src / f"{slice_id}.py").write_text(f"print('{slice_id}')\n", encoding="utf-8")
    subprocess.run(["git", "add", f"src/{slice_id}.py"], cwd=repo, check=True, capture_output=True)
    trailer = suggested_trailer(slice_id)
    subprocess.run(
        ["git", "commit", "-m", f"{message}\n\n{trailer}"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    return git_head_sha(repo)


def git_head_sha(repo: Path) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()


def git_log_messages(repo: Path, *, count: int = 5) -> list[str]:
    result = subprocess.run(
        ["git", "log", f"-{count}", "--format=%s"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in result.stdout.splitlines() if line]


def assert_work_order_action(result: dict[str, Any], action: WorkOrderAction) -> None:
    assert result["ok"] is True
    assert result["work_order"] is not None
    assert result["work_order"]["action"] == action.value


def assert_dispatch_state(context: TransitionContext, state: DispatchState) -> None:
    assert context.integrity._load_bundle().plan.dispatch.state == state


def assert_pitch_state(context: TransitionContext, pitch_id: str, state: PitchState) -> None:
    assert context.integrity._load_bundle().plan.pitches[pitch_id].state == state


def assert_revision_advanced(before: int, after: int) -> None:
    assert after == before + 1


def assert_separate_product_and_sor_commits(
    repo: Path,
    *,
    product_sha: str,
    revision_before: int,
    revision_after: int,
) -> None:
    sor_sha = git_head_sha(repo)
    assert sor_sha != product_sha
    assert revision_after == revision_before + 1
    latest_message = git_log_messages(repo, count=1)[0]
    assert "circleai:" in latest_message.lower()
    parent_sha = subprocess.run(
        ["git", "rev-parse", "HEAD~1"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    assert parent_sha == product_sha


def integrity(context: TransitionContext) -> PlanIntegrity:
    return context.integrity
