"""T07 — consumer-path journey: mid-bet replan_bet + fill_gap without breaking invariants."""

from __future__ import annotations

import asyncio
from pathlib import Path

from circleai.git_sor.adapter import GitSorAdapter
from circleai.models import RejectionCode
from circleai.models.enums import DispatchState, PitchState, SliceState
from circleai.plan_audit import EvidenceAuditor, PlanAuditor
from circleai.workspace.store import WorkspaceStore

from contract_helpers import full_pitch_fields, product_commit, seed_sor
from journey_helpers.agent_apply import finish_mutator_result
from journey_helpers.scripted_mcp_client import ScriptedMcpClient

INITIAL_SLICE_IDS = ("s1", "s2")
GAP_SLICE_ID = "s3"


async def _run_pivot_path(repo: Path, store: WorkspaceStore) -> int:
    """Drive pivot journey via MCP; return final revision."""
    seed_sor(repo, store)

    async with ScriptedMcpClient(repo) as client:
        orient0 = ScriptedMcpClient.assert_ok(await client.orient())
        revision = orient0["revision"]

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
                    slices=[
                        {"id": sid, "title": f"Slice {sid}"} for sid in INITIAL_SLICE_IDS
                    ],
                    backlog_order=list(INITIAL_SLICE_IDS),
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

        with client.as_human():
            armed = ScriptedMcpClient.assert_ok(
                await client.arm_dispatch(revision, slice_id="s1")
            )
            finish_mutator_result(repo, store, armed)
            revision = armed["revision"]

        with client.as_agent():
            started = ScriptedMcpClient.assert_ok(
                await client.start_slice(revision, "s1")
            )
            finish_mutator_result(repo, store, started)
            revision = started["revision"]

        product_commit(repo, "s1")

        with client.as_agent():
            completed = ScriptedMcpClient.assert_ok(
                await client.complete_slice(revision, "s1")
            )
            finish_mutator_result(repo, store, completed)
            revision = completed["revision"]

        bundle = GitSorAdapter(repo).load()
        assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
        assert bundle.plan.dispatch.armed_slice_id is None

        with client.as_human():
            armed_s2 = ScriptedMcpClient.assert_ok(
                await client.arm_dispatch(revision, slice_id="s2")
            )
            finish_mutator_result(repo, store, armed_s2)
            revision = armed_s2["revision"]

        with client.as_agent():
            started_s2 = ScriptedMcpClient.assert_ok(
                await client.start_slice(revision, "s2")
            )
            finish_mutator_result(repo, store, started_s2)
            revision = started_s2["revision"]

            replanned = ScriptedMcpClient.assert_ok(
                await client.fail_fast(
                    revision,
                    "s2",
                    "replan_bet",
                    empty_judgment="fill_gap",
                )
            )
            finish_mutator_result(repo, store, replanned)
            revision = replanned["revision"]

        bundle = GitSorAdapter(repo).load()
        assert bundle.plan.slices["s1"].state == SliceState.DONE
        assert bundle.plan.slices["s2"].state == SliceState.SUPERSEDED
        assert bundle.plan.dispatch.state == DispatchState.EMPTY_BACKLOG_FILL_GAP

        with client.as_agent():
            gap_fill = ScriptedMcpClient.assert_ok(
                await client.backlog_upsert(
                    slices=[{"id": GAP_SLICE_ID, "title": "Gap slice"}],
                    backlog_order=[GAP_SLICE_ID],
                    gap_fill=True,
                    expected_revision=revision,
                )
            )
            finish_mutator_result(repo, store, gap_fill)
            revision = gap_fill["revision"]

            agent_arm = await client.arm_dispatch(revision)
            assert agent_arm["ok"] is False
            assert agent_arm["code"] == RejectionCode.ILLEGAL_ACTOR.value

        with client.as_human():
            armed_s3 = ScriptedMcpClient.assert_ok(
                await client.arm_dispatch(revision, slice_id=GAP_SLICE_ID)
            )
            finish_mutator_result(repo, store, armed_s3)
            revision = armed_s3["revision"]

        with client.as_agent():
            started_s3 = ScriptedMcpClient.assert_ok(
                await client.start_slice(revision, GAP_SLICE_ID)
            )
            finish_mutator_result(repo, store, started_s3)
            revision = started_s3["revision"]

        product_commit(repo, GAP_SLICE_ID)

        with client.as_agent():
            completed_s3 = ScriptedMcpClient.assert_ok(
                await client.complete_slice(revision, GAP_SLICE_ID)
            )
            finish_mutator_result(repo, store, completed_s3)
            end_revision = completed_s3["revision"]

    return end_revision


def test_journey_pivot_path(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    end_revision = asyncio.run(_run_pivot_path(temp_git_repo, workspace_store))

    assert end_revision > 1

    bundle = GitSorAdapter(temp_git_repo).load()
    assert bundle.plan.pitches["p1"].state == PitchState.ACTIVE
    assert bundle.plan.slices["s1"].state == SliceState.DONE
    assert bundle.plan.slices["s1"].evidence_sha is not None
    assert bundle.plan.slices["s2"].state == SliceState.SUPERSEDED
    assert bundle.plan.slices[GAP_SLICE_ID].state == SliceState.DONE
    assert bundle.plan.slices[GAP_SLICE_ID].evidence_sha is not None
    assert bundle.plan.dispatch.state != DispatchState.DISPATCH_ARMED
    assert bundle.plan.dispatch.armed_slice_id is None

    PlanAuditor(temp_git_repo).assert_clean()
    EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).assert_clean()
