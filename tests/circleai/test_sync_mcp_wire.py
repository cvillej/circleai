"""MCP wire tests for agent-apply sync envelope fields (S09)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from circleai.models.sync import ApplyMode
from circleai.workspace.apply import apply_dict_file_bundle
from circleai.workspace.store import WorkspaceStore

from contract_helpers import full_pitch_fields, seed_sor
from journey_helpers.scripted_mcp_client import ScriptedMcpClient


@pytest.fixture
def workspace_store(db_session: Session) -> WorkspaceStore:
    return WorkspaceStore(db_session)


def test_mcp_pitch_upsert_returns_sync_fields_on_wire(
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    seed_sor(temp_git_repo)

    async def run() -> None:
        async with ScriptedMcpClient(temp_git_repo) as client:
            with client.as_agent():
                result = ScriptedMcpClient.assert_ok(
                    await client.pitch_upsert(
                        "p1",
                        queue_position=0,
                        fields=full_pitch_fields().model_dump(),
                    )
                )

        assert result["pending_apply"] is True
        assert result["apply_mode"] == ApplyMode.SOFT_DRAFT.value
        assert result["file_bundle"]
        assert result["bundle_hash"]
        assert result["commit_reminder"]
        assert "file_bundle" not in result or isinstance(result["file_bundle"], list)
        for entry in result["file_bundle"]:
            assert "path" in entry
            assert "content" in entry
            assert "sha256" in entry

    asyncio.run(run())


def test_mcp_propose_gate_returns_durable_sync_fields_on_wire(
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    context = seed_sor(temp_git_repo)

    async def run() -> None:
        async with ScriptedMcpClient(temp_git_repo) as client:
            with client.as_agent():
                upsert = ScriptedMcpClient.assert_ok(
                    await client.pitch_upsert(
                        "p1",
                        queue_position=0,
                        fields=full_pitch_fields().model_dump(),
                    )
                )
                apply_dict_file_bundle(temp_git_repo, upsert)
                await client.orient()

                shaped_mark = ScriptedMcpClient.assert_ok(
                    await client.pitch_mark_shaped(upsert["revision"], "p1")
                )
                apply_dict_file_bundle(temp_git_repo, shaped_mark)
                await client.orient()

                result = ScriptedMcpClient.assert_ok(
                    await client.propose_gate(
                        shaped_mark["revision"],
                        "bet",
                        approval_id="bet-1",
                        target_pitch_id="p1",
                    )
                )

        assert result["pending_apply"] is True
        assert result["apply_mode"] == ApplyMode.DURABLE_TRANSITION.value
        assert result["file_bundle"]
        assert result["bundle_hash"]
        assert result["commit_reminder"]
        assert result["suggested_commit_message"] == f"circleai: propose_gate [{result['revision']}]"

    asyncio.run(run())


def test_mcp_issue_tools_omit_file_bundle(
    temp_git_repo: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CIRCLEAI_AGENT_APPLY", "1")
    seed_sor(temp_git_repo)

    async def run() -> None:
        async with ScriptedMcpClient(temp_git_repo) as client:
            listed = ScriptedMcpClient.assert_ok(await client.call("issue_list"))
            assert "file_bundle" not in listed

            with client.as_agent(session_id="wire-test-agent"):
                created = ScriptedMcpClient.assert_ok(
                    await client.call(
                        "issue_create",
                        type="bug",
                        title="wire test",
                        description="",
                    )
                )
            assert "file_bundle" not in created

    asyncio.run(run())
