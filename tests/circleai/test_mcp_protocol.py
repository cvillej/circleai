"""MCP protocol smoke suite (T05) — tool catalog, orient envelope, actor enforcement."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.models import RejectionCode
from circleai.workspace.store import WorkspaceStore

from contract_helpers import seed_active_pitch, seed_backlog, seed_sor
from journey_helpers.scripted_mcp_client import ScriptedMcpClient

EXPECTED_TOOLS = frozenset(
    {
        "orient",
        "arm_dispatch",
        "start_slice",
        "complete_slice",
        "fail_fast",
        "propose_gate",
        "resolve_gate",
        "pitch_upsert",
        "pitch_mark_shaped",
        "pitch_reorder",
        "patch_pitch",
        "backlog_upsert",
        "adr_list",
        "adr_get",
        "unblock",
        "fix_tree",
        "issue_create",
        "issue_list",
        "issue_get",
        "issue_accept",
        "issue_complete",
    }
)


@pytest.fixture
def workspace_store(db_session: Session) -> WorkspaceStore:
    return WorkspaceStore(db_session)


def test_list_tools_matches_catalog(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    seed_sor(temp_git_repo, workspace_store)

    async def run() -> None:
        async with ScriptedMcpClient(temp_git_repo) as client:
            tool_names = set(await client.list_tools())

        assert tool_names == EXPECTED_TOOLS
        assert len(tool_names) == 21

    asyncio.run(run())


def test_orient_work_order_envelope(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    seed_sor(temp_git_repo, workspace_store)

    async def run() -> None:
        async with ScriptedMcpClient(temp_git_repo) as client:
            result = ScriptedMcpClient.assert_ok(await client.orient())

        assert {"ok", "work_order", "revision"}.issubset(result)
        assert isinstance(result["work_order"]["action"], str)

    asyncio.run(run())


def test_arm_dispatch_rejects_agent(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    revision = seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)
    revision = context.integrity._load_bundle().manifest.revision

    async def run() -> None:
        async with ScriptedMcpClient(temp_git_repo) as client:
            with client.as_agent():
                result = await client.arm_dispatch(expected_revision=revision)

        assert result["ok"] is False
        assert result["code"] == RejectionCode.ILLEGAL_ACTOR.value
        assert "human" in result["message"].lower()

    asyncio.run(run())
