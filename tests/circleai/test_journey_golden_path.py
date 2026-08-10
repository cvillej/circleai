"""T06 — consumer-path journey: shape bet, three-slice handshake, ship."""

from __future__ import annotations

import asyncio
import subprocess
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.execution import suggested_trailer
from circleai.git_sor.adapter import GitSorAdapter
from circleai.models.enums import DispatchState, PitchState, SliceState
from circleai.plan_audit import EvidenceAuditor, PlanAuditor

from circleai.workspace.store import WorkspaceStore
from contract_helpers import full_pitch_fields, git_head_sha, product_commit, seed_sor
from sync_test_helpers import rehydrate_store, write_tree_legacy
from journey_helpers.agent_apply import finish_mutator_result
from journey_helpers.scripted_mcp_client import ScriptedMcpClient

SLICE_IDS = ("s1", "s2", "s3")


async def _run_golden_path_ship(repo: Path, store: WorkspaceStore) -> tuple[int, int]:
    """Drive full ship journey via MCP; return (start_revision, end_revision)."""
    seed_sor(repo, store)

    async with ScriptedMcpClient(repo) as client:
        orient0 = ScriptedMcpClient.assert_ok(await client.orient())
        start_revision = orient0["revision"]

        with client.as_agent():
            upsert = ScriptedMcpClient.assert_ok(
                await client.pitch_upsert(
                    "p1",
                    queue_position=0,
                    fields=full_pitch_fields().model_dump(),
                )
            )
            finish_mutator_result(repo, store, upsert)
            revision = upsert["revision"]

            shaped = ScriptedMcpClient.assert_ok(
                await client.pitch_mark_shaped(revision, "p1")
            )
            finish_mutator_result(repo, store, shaped)
            revision = shaped["revision"]

            backlog = ScriptedMcpClient.assert_ok(
                await client.backlog_upsert(
                    slices=[{"id": sid, "title": f"Slice {sid}"} for sid in SLICE_IDS],
                    backlog_order=list(SLICE_IDS),
                    expected_revision=revision,
                )
            )
            finish_mutator_result(repo, store, backlog)
            revision = backlog["revision"]

            bet_proposed = ScriptedMcpClient.assert_ok(
                await client.propose_gate(
                    revision,
                    "bet",
                    approval_id="bet-1",
                    target_pitch_id="p1",
                )
            )
            finish_mutator_result(repo, store, bet_proposed)
            revision = bet_proposed["revision"]

        with client.as_human():
            bet_resolved = ScriptedMcpClient.assert_ok(
                await client.resolve_gate(revision, "bet-1", "approve")
            )
            finish_mutator_result(repo, store, bet_resolved)
            revision = bet_resolved["revision"]

        for slice_id in SLICE_IDS:
            with client.as_human():
                armed = ScriptedMcpClient.assert_ok(
                    await client.arm_dispatch(revision, slice_id=slice_id)
                )
                finish_mutator_result(repo, store, armed)
                revision = armed["revision"]

            with client.as_agent():
                started = ScriptedMcpClient.assert_ok(
                    await client.start_slice(revision, slice_id)
                )
                finish_mutator_result(repo, store, started)
                revision = started["revision"]

            product_commit(repo, slice_id)

            with client.as_agent():
                completed = ScriptedMcpClient.assert_ok(
                    await client.complete_slice(revision, slice_id)
                )
                finish_mutator_result(repo, store, completed)
                revision = completed["revision"]

        with client.as_agent():
            ship_proposed = ScriptedMcpClient.assert_ok(
                await client.propose_gate(
                    revision,
                    "ship",
                    approval_id="ship-1",
                    target_pitch_id="p1",
                )
            )
            finish_mutator_result(repo, store, ship_proposed)
            revision = ship_proposed["revision"]

        with client.as_human():
            ship_resolved = ScriptedMcpClient.assert_ok(
                await client.resolve_gate(revision, "ship-1", "approve")
            )
            finish_mutator_result(repo, store, ship_resolved)
            end_revision = ship_resolved["revision"]

    return start_revision, end_revision


def test_journey_golden_path_ship(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    start_revision, end_revision = asyncio.run(
        _run_golden_path_ship(temp_git_repo, workspace_store)
    )

    assert end_revision > start_revision

    bundle = GitSorAdapter(temp_git_repo).load()
    assert bundle.plan.pitches["p1"].state == PitchState.SHIPPED
    assert bundle.plan.dispatch.state == DispatchState.IDLE_NO_BET
    for slice_id in SLICE_IDS:
        assert bundle.plan.slices[slice_id].state == SliceState.DONE
        assert bundle.plan.slices[slice_id].evidence_sha is not None

    PlanAuditor(temp_git_repo).assert_clean()
    EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).assert_clean()


def test_journey_wrong_trailer_fails_evidence_audit(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    asyncio.run(_run_golden_path_ship(temp_git_repo, workspace_store))
    bundle = GitSorAdapter(temp_git_repo).load()

    src = temp_git_repo / "src"
    src.mkdir(exist_ok=True)
    (src / "bad.py").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/bad.py"], cwd=temp_git_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", f"wrong trailer\n\n{suggested_trailer('s99')}"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )
    wrong_sha = git_head_sha(temp_git_repo)

    bundle.plan.slices["s2"].evidence_sha = wrong_sha
    write_tree_legacy(temp_git_repo, bundle)
    rehydrate_store(temp_git_repo, workspace_store)

    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert not report.ok
    assert any(v.check == "done_slice_evidence" for v in report.violations)
