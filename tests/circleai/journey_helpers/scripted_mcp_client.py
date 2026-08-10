"""Scripted MCP client for journey tests — consumer-path wire to CircleAI tools."""

from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from mcp.client import Client
from mcp.types import CallToolResult

from circleai.transition_api import server as mcp_server_module
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.server import create_mcp_server, set_context

_SESSION_TOOLS = frozenset({"start_slice", "complete_slice", "fail_fast", "issue_create"})


def parse_tool_result(result: CallToolResult) -> dict[str, Any]:
    """Extract the CircleAI dict envelope from an MCP call_tool result."""
    structured = getattr(result, "structured_content", None)
    if structured is not None:
        return structured
    if result.content:
        return json.loads(result.content[0].text)
    raise ValueError("MCP tool returned no parseable content")


class ScriptedMcpClient:
    """In-memory MCP client bound to a temp git repo (mcp 2.0 Client transport)."""

    def __init__(self, repo_root: Path | str) -> None:
        self.repo_root = Path(repo_root)
        self._client: Client | None = None
        self._role_defaults: dict[str, Any] = {}
        self._prior_context: TransitionContext | None = None

    async def __aenter__(self) -> ScriptedMcpClient:
        self._prior_context = mcp_server_module._context
        set_context(TransitionContext.from_repo(self.repo_root))
        self._client = Client(create_mcp_server())
        await self._client.__aenter__()
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._client is not None:
            await self._client.__aexit__(*exc)
            self._client = None
        set_context(self._prior_context)

    @contextmanager
    def as_human(self):
        prior = self._role_defaults
        self._role_defaults = {"actor": "human"}
        try:
            yield self
        finally:
            self._role_defaults = prior

    @contextmanager
    def as_agent(self, session_id: str = "test-agent-1"):
        prior = self._role_defaults
        self._role_defaults = {"actor": "agent", "session_id": session_id}
        try:
            yield self
        finally:
            self._role_defaults = prior

    @staticmethod
    def assert_ok(result: dict[str, Any]) -> dict[str, Any]:
        assert result.get("ok") is True, result
        return result

    async def call(self, name: str, **kwargs: Any) -> dict[str, Any]:
        merged = dict(self._role_defaults)
        if name in _SESSION_TOOLS and "session_id" not in kwargs and "session_id" in merged:
            merged.setdefault("session_id", merged.pop("session_id", None))
        merged.update(kwargs)
        if name not in _SESSION_TOOLS:
            merged.pop("session_id", None)
        assert self._client is not None
        raw = await self._client.call_tool(name, merged)
        return parse_tool_result(raw)

    async def list_tools(self) -> list[str]:
        assert self._client is not None
        result = await self._client.list_tools()
        return sorted(tool.name for tool in result.tools)

    async def orient(self) -> dict[str, Any]:
        return await self.call("orient")

    async def arm_dispatch(
        self,
        expected_revision: int,
        *,
        slice_id: str | None = None,
        cancel: bool = False,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self.call(
            "arm_dispatch",
            expected_revision=expected_revision,
            slice_id=slice_id,
            cancel=cancel,
            **kwargs,
        )

    async def start_slice(
        self,
        expected_revision: int,
        slice_id: str,
        *,
        session_id: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "expected_revision": expected_revision,
            "slice_id": slice_id,
            **kwargs,
        }
        if session_id is not None:
            payload["session_id"] = session_id
        return await self.call("start_slice", **payload)

    async def complete_slice(
        self,
        expected_revision: int,
        slice_id: str,
        *,
        session_id: str | None = None,
        head_sha: str | None = None,
        empty_judgment: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "expected_revision": expected_revision,
            "slice_id": slice_id,
            **kwargs,
        }
        if session_id is not None:
            payload["session_id"] = session_id
        if head_sha is not None:
            payload["head_sha"] = head_sha
        if empty_judgment is not None:
            payload["empty_judgment"] = empty_judgment
        return await self.call("complete_slice", **payload)

    async def fail_fast(
        self,
        expected_revision: int,
        slice_id: str,
        subtype: str,
        *,
        session_id: str | None = None,
        abandon_outcome: str = "open",
        blocked_reason: str | None = None,
        split_children: list[dict[str, Any]] | None = None,
        split_backlog_order: list[str] | None = None,
        replan_backlog_order: list[str] | None = None,
        replan_slices: dict[str, dict[str, Any]] | None = None,
        reshape_gate_kind: str = "cut",
        approval_id: str | None = None,
        empty_judgment: str | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "expected_revision": expected_revision,
            "slice_id": slice_id,
            "subtype": subtype,
            "abandon_outcome": abandon_outcome,
            "reshape_gate_kind": reshape_gate_kind,
            **kwargs,
        }
        if session_id is not None:
            payload["session_id"] = session_id
        if blocked_reason is not None:
            payload["blocked_reason"] = blocked_reason
        if split_children is not None:
            payload["split_children"] = split_children
        if split_backlog_order is not None:
            payload["split_backlog_order"] = split_backlog_order
        if replan_backlog_order is not None:
            payload["replan_backlog_order"] = replan_backlog_order
        if replan_slices is not None:
            payload["replan_slices"] = replan_slices
        if approval_id is not None:
            payload["approval_id"] = approval_id
        if empty_judgment is not None:
            payload["empty_judgment"] = empty_judgment
        return await self.call("fail_fast", **payload)

    async def pitch_upsert(
        self,
        pitch_id: str,
        *,
        queue_position: int | None = None,
        fields: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self.call(
            "pitch_upsert",
            pitch_id=pitch_id,
            queue_position=queue_position,
            fields=fields,
            **kwargs,
        )

    async def pitch_mark_shaped(
        self,
        expected_revision: int,
        pitch_id: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self.call(
            "pitch_mark_shaped",
            expected_revision=expected_revision,
            pitch_id=pitch_id,
            **kwargs,
        )

    async def propose_gate(
        self,
        expected_revision: int,
        kind: str,
        *,
        approval_id: str | None = None,
        target_pitch_id: str | None = None,
        target_adr_id: str | None = None,
        draft: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self.call(
            "propose_gate",
            expected_revision=expected_revision,
            kind=kind,
            approval_id=approval_id,
            target_pitch_id=target_pitch_id,
            target_adr_id=target_adr_id,
            draft=draft,
            **kwargs,
        )

    async def resolve_gate(
        self,
        expected_revision: int,
        approval_id: str,
        resolution: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return await self.call(
            "resolve_gate",
            expected_revision=expected_revision,
            approval_id=approval_id,
            resolution=resolution,
            **kwargs,
        )

    async def backlog_upsert(
        self,
        slices: list[dict[str, Any]],
        backlog_order: list[str],
        *,
        gap_fill: bool = False,
        expected_revision: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "slices": slices,
            "backlog_order": backlog_order,
            "gap_fill": gap_fill,
            **kwargs,
        }
        if expected_revision is not None:
            payload["expected_revision"] = expected_revision
        return await self.call("backlog_upsert", **payload)
