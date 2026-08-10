"""Smoke tests for ScriptedMcpClient (T04)."""

from __future__ import annotations

import asyncio
from pathlib import Path

from circleai.models import RejectionCode, WorkOrderAction

from contract_helpers import (
    full_pitch_fields,
    seed_active_pitch,
    seed_backlog,
    seed_sor,
)
from journey_helpers.scripted_mcp_client import ScriptedMcpClient


def test_golden_path_shape_and_propose_via_mcp(temp_git_repo: Path) -> None:
    seed_sor(temp_git_repo)

    async def run() -> None:
        async with ScriptedMcpClient(temp_git_repo) as client:
            orient0 = ScriptedMcpClient.assert_ok(await client.orient())
            assert orient0["revision"] == 1
            assert orient0["work_order"]["action"] == WorkOrderAction.PITCH_UPSERT.value

            with client.as_agent():
                upsert = ScriptedMcpClient.assert_ok(
                    await client.pitch_upsert(
                        "p1",
                        queue_position=0,
                        fields=full_pitch_fields().model_dump(),
                    )
                )
                revision = upsert["revision"]

                shaped = ScriptedMcpClient.assert_ok(
                    await client.pitch_mark_shaped(revision, "p1")
                )
                revision = shaped["revision"]

                proposed = ScriptedMcpClient.assert_ok(
                    await client.propose_gate(
                        revision,
                        "bet",
                        approval_id="bet-1",
                        target_pitch_id="p1",
                    )
                )

            final = ScriptedMcpClient.assert_ok(await client.orient())
            assert final["revision"] == proposed["revision"]
            assert final["revision"] > orient0["revision"]
            assert final["work_order"]["action"] == WorkOrderAction.WAIT_FOR_APPROVAL.value

    asyncio.run(run())


def test_arm_dispatch_rejects_agent_via_mcp(temp_git_repo: Path) -> None:
    context = seed_sor(temp_git_repo)
    revision = seed_active_pitch(context)
    seed_backlog(context)
    revision = context.integrity._load_bundle().manifest.revision

    async def run() -> None:
        async with ScriptedMcpClient(temp_git_repo) as client:
            with client.as_agent():
                result = await client.arm_dispatch(expected_revision=revision)

            assert result["ok"] is False
            assert result["code"] == RejectionCode.ILLEGAL_ACTOR.value
            assert "human" in result["message"].lower()

    asyncio.run(run())
