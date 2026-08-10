"""T08 — consumer-path journey: ship pitch A, bet and implement pitch B."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.git_sor.adapter import GitSorAdapter
from circleai.models.enums import DispatchState, PitchState, SliceState, WorkOrderAction
from circleai.plan_audit import EvidenceAuditor, PlanAuditor
from circleai.workspace.store import WorkspaceStore

from contract_helpers import full_pitch_fields, product_commit, seed_sor
from journey_helpers.agent_apply import finish_mutator_result
from journey_helpers.scripted_mcp_client import ScriptedMcpClient

P1_SLICE = "s1"
P2_SLICE = "s2"

_LEGAL_FINAL_ACTIONS = frozenset(
    {
        WorkOrderAction.AWAIT_DISPATCH.value,
        WorkOrderAction.READY_TO_SHIP.value,
        WorkOrderAction.PROPOSE_GATE.value,
        WorkOrderAction.FILL_GAP.value,
        WorkOrderAction.NEEDS_REPLAN.value,
    }
)


async def _complete_slice_handshake(
    client: ScriptedMcpClient,
    repo: Path,
    store: WorkspaceStore,
    revision: int,
    slice_id: str,
) -> int:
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
        return completed["revision"]


async def _run_multi_pitch(repo: Path, store: WorkspaceStore) -> tuple[int, dict[str, object]]:
    """Drive multi-pitch lifecycle via MCP; return (end_revision, final_orient)."""
    seed_sor(repo, store)

    async with ScriptedMcpClient(repo) as client:
        orient0 = ScriptedMcpClient.assert_ok(await client.orient())
        start_revision = orient0["revision"]
        revision = start_revision

        with client.as_agent():
            p1_fields = full_pitch_fields().model_dump()
            p2_fields = full_pitch_fields().model_dump()
            p2_fields["problem"] = "Second pitch problem"

            upsert_p1 = ScriptedMcpClient.assert_ok(
                await client.pitch_upsert(
                    "p1",
                    queue_position=0,
                    fields=p1_fields,
                )
            )
            finish_mutator_result(repo, store, upsert_p1)
            revision = upsert_p1["revision"]

            upsert_p2 = ScriptedMcpClient.assert_ok(
                await client.pitch_upsert(
                    "p2",
                    queue_position=1,
                    fields=p2_fields,
                )
            )
            finish_mutator_result(repo, store, upsert_p2)
            revision = upsert_p2["revision"]

            shaped_p1 = ScriptedMcpClient.assert_ok(
                await client.pitch_mark_shaped(revision, "p1")
            )
            finish_mutator_result(repo, store, shaped_p1)
            revision = shaped_p1["revision"]

            shaped_p2 = ScriptedMcpClient.assert_ok(
                await client.pitch_mark_shaped(revision, "p2")
            )
            finish_mutator_result(repo, store, shaped_p2)
            revision = shaped_p2["revision"]

            backlog_p1 = ScriptedMcpClient.assert_ok(
                await client.backlog_upsert(
                    slices=[{"id": P1_SLICE, "title": "Pitch A slice"}],
                    backlog_order=[P1_SLICE],
                    expected_revision=revision,
                )
            )
            finish_mutator_result(repo, store, backlog_p1)
            revision = backlog_p1["revision"]

            bet_p1_proposed = ScriptedMcpClient.assert_ok(
                await client.propose_gate(
                    revision,
                    "bet",
                    approval_id="bet-p1",
                    target_pitch_id="p1",
                )
            )
            finish_mutator_result(repo, store, bet_p1_proposed)
            revision = bet_p1_proposed["revision"]

        with client.as_human():
            bet_p1_resolved = ScriptedMcpClient.assert_ok(
                await client.resolve_gate(revision, "bet-p1", "approve")
            )
            finish_mutator_result(repo, store, bet_p1_resolved)
            revision = bet_p1_resolved["revision"]

        revision = await _complete_slice_handshake(client, repo, store, revision, P1_SLICE)

        with client.as_agent():
            ship_proposed = ScriptedMcpClient.assert_ok(
                await client.propose_gate(
                    revision,
                    "ship",
                    approval_id="ship-p1",
                    target_pitch_id="p1",
                )
            )
            finish_mutator_result(repo, store, ship_proposed)
            revision = ship_proposed["revision"]

        with client.as_human():
            ship_resolved = ScriptedMcpClient.assert_ok(
                await client.resolve_gate(revision, "ship-p1", "approve")
            )
            finish_mutator_result(repo, store, ship_resolved)
            revision = ship_resolved["revision"]

        post_ship_orient = ScriptedMcpClient.assert_ok(await client.orient())
        assert post_ship_orient["work_order"]["action"] == WorkOrderAction.PROPOSE_GATE.value
        assert post_ship_orient["work_order"]["args"]["pitch_id"] == "p2"

        bundle = GitSorAdapter(repo).load()
        assert bundle.plan.pitches["p1"].state == PitchState.SHIPPED
        assert bundle.plan.dispatch.state == DispatchState.IDLE_NO_BET

        with client.as_agent():
            backlog_p2 = ScriptedMcpClient.assert_ok(
                await client.backlog_upsert(
                    slices=[{"id": P2_SLICE, "title": "Pitch B slice"}],
                    backlog_order=[P2_SLICE],
                    expected_revision=revision,
                )
            )
            finish_mutator_result(repo, store, backlog_p2)
            revision = backlog_p2["revision"]

            bet_p2_proposed = ScriptedMcpClient.assert_ok(
                await client.propose_gate(
                    revision,
                    "bet",
                    approval_id="bet-p2",
                    target_pitch_id="p2",
                )
            )
            finish_mutator_result(repo, store, bet_p2_proposed)
            revision = bet_p2_proposed["revision"]

        with client.as_human():
            bet_p2_resolved = ScriptedMcpClient.assert_ok(
                await client.resolve_gate(revision, "bet-p2", "approve")
            )
            finish_mutator_result(repo, store, bet_p2_resolved)
            revision = bet_p2_resolved["revision"]

        revision = await _complete_slice_handshake(client, repo, store, revision, P2_SLICE)

        final_orient = ScriptedMcpClient.assert_ok(await client.orient())
        end_revision = revision

    return end_revision, final_orient


def test_journey_multi_pitch_lifecycle(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    end_revision, final_orient = asyncio.run(
        _run_multi_pitch(temp_git_repo, workspace_store)
    )

    assert end_revision > 1
    assert final_orient["ok"] is True
    assert final_orient["work_order"]["action"] in _LEGAL_FINAL_ACTIONS

    bundle = GitSorAdapter(temp_git_repo).load()
    assert bundle.plan.pitches["p1"].state == PitchState.SHIPPED
    assert bundle.plan.pitches["p2"].state == PitchState.ACTIVE

    active_pitches = [
        pitch_id
        for pitch_id, pitch in bundle.plan.pitches.items()
        if pitch.state == PitchState.ACTIVE
    ]
    assert len(active_pitches) == 1
    assert active_pitches[0] == "p2"

    assert bundle.plan.slices[P1_SLICE].state == SliceState.DONE
    assert bundle.plan.slices[P1_SLICE].evidence_sha is not None
    assert bundle.plan.slices[P2_SLICE].state == SliceState.DONE
    assert bundle.plan.slices[P2_SLICE].evidence_sha is not None

    PlanAuditor(temp_git_repo).assert_clean()
    EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).assert_clean()
