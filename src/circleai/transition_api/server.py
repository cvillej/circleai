"""Stdio MCP server entrypoint for CircleAI TransitionApi (C11)."""

from __future__ import annotations

import sys
from typing import Any

from mcp.server.mcpserver import MCPServer

from circleai import __version__
from circleai.config import get_settings
from circleai.logging import configure_logging, configure_otel, get_logger
from circleai.transition_api.context import TransitionContext, create_context
from circleai.transition_api.handlers import (
    handle_adr_get,
    handle_adr_list,
    handle_arm_dispatch,
    handle_backlog_upsert,
    handle_complete_slice,
    handle_fail_fast,
    handle_fix_tree,
    handle_issue_accept,
    handle_issue_complete,
    handle_issue_create,
    handle_issue_get,
    handle_issue_list,
    handle_orient,
    handle_patch_pitch,
    handle_pitch_mark_shaped,
    handle_pitch_reorder,
    handle_pitch_upsert,
    handle_propose_gate,
    handle_resolve_gate,
    handle_start_slice,
    handle_unblock,
)

_server: MCPServer | None = None
_context: TransitionContext | None = None


def get_context() -> TransitionContext:
    global _context
    if _context is None:
        _context = create_context()
    return _context


def set_context(ctx: TransitionContext) -> None:
    """Replace the active working-tree context (tests)."""
    global _context
    _context = ctx


def create_mcp_server() -> MCPServer:
    """Build and register the CircleAI MCP tool catalog."""
    mcp = MCPServer(
        name="circleai",
        version=__version__,
        instructions=(
            "CircleAI RepoPlan control plane (HITL SDLC). "
            "MUST call orient before product implementation; follow WorkOrder.action exactly. "
            "Mutators: actor=agent; session tools need session_id. "
            "When mutators return file_bundle, write .circleai/ paths exactly and commit SOR "
            "when commit_reminder is present (separate from product commits). "
            "Human-only (agents MUST NOT): arm_dispatch, resolve_gate, fix_tree, "
            "issue_accept, issue_complete. "
            "Full agent guide: docs/agent-intro.md"
        ),
    )

    @mcp.tool(description="Pure-read WorkOrder projection for current RepoPlan state.")
    def orient() -> dict[str, Any]:
        return handle_orient(get_context())

    @mcp.tool(description="Arm dispatch for the next slice (human-only).")
    def arm_dispatch(
        actor: str,
        expected_revision: int,
        slice_id: str | None = None,
        cancel: bool = False,
    ) -> dict[str, Any]:
        return handle_arm_dispatch(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            slice_id=slice_id,
            cancel=cancel,
        )

    @mcp.tool(description="Claim an armed slice and start a session.")
    def start_slice(
        actor: str,
        expected_revision: int,
        slice_id: str,
        session_id: str,
    ) -> dict[str, Any]:
        return handle_start_slice(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            slice_id=slice_id,
            session_id=session_id,
        )

    @mcp.tool(description="Mark a claimed slice done after product trailer evidence.")
    def complete_slice(
        actor: str,
        expected_revision: int,
        slice_id: str,
        session_id: str,
        head_sha: str | None = None,
        empty_judgment: str | None = None,
    ) -> dict[str, Any]:
        return handle_complete_slice(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            slice_id=slice_id,
            session_id=session_id,
            head_sha=head_sha,
            empty_judgment=empty_judgment,
        )

    @mcp.tool(description="Execute a fail_fast recovery transition on a claimed slice.")
    def fail_fast(
        actor: str,
        expected_revision: int,
        slice_id: str,
        subtype: str,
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
    ) -> dict[str, Any]:
        return handle_fail_fast(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            slice_id=slice_id,
            subtype=subtype,
            session_id=session_id,
            abandon_outcome=abandon_outcome,
            blocked_reason=blocked_reason,
            split_children=split_children,
            split_backlog_order=split_backlog_order,
            replan_backlog_order=replan_backlog_order,
            replan_slices=replan_slices,
            reshape_gate_kind=reshape_gate_kind,
            approval_id=approval_id,
            empty_judgment=empty_judgment,
        )

    @mcp.tool(description="Propose an Approval gate.")
    def propose_gate(
        actor: str,
        expected_revision: int,
        kind: str,
        approval_id: str | None = None,
        target_pitch_id: str | None = None,
        target_adr_id: str | None = None,
        draft: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return handle_propose_gate(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            kind=kind,
            approval_id=approval_id,
            target_pitch_id=target_pitch_id,
            target_adr_id=target_adr_id,
            draft=draft,
        )

    @mcp.tool(description="Resolve a pending Approval gate (human-only).")
    def resolve_gate(
        actor: str,
        expected_revision: int,
        approval_id: str,
        resolution: str,
    ) -> dict[str, Any]:
        return handle_resolve_gate(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            approval_id=approval_id,
            resolution=resolution,
        )

    @mcp.tool(description="Create or update a pitch (soft draft allowed).")
    def pitch_upsert(
        actor: str,
        pitch_id: str,
        queue_position: int | None = None,
        fields: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return handle_pitch_upsert(
            get_context(),
            actor=actor,
            pitch_id=pitch_id,
            queue_position=queue_position,
            fields=fields,
        )

    @mcp.tool(description="Mark a pitch shaped (durable SOR).")
    def pitch_mark_shaped(
        actor: str,
        expected_revision: int,
        pitch_id: str,
    ) -> dict[str, Any]:
        return handle_pitch_mark_shaped(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            pitch_id=pitch_id,
        )

    @mcp.tool(description="Reorder the pitch queue.")
    def pitch_reorder(
        actor: str,
        ordered_ids: list[str],
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        return handle_pitch_reorder(
            get_context(),
            actor=actor,
            ordered_ids=ordered_ids,
            expected_revision=expected_revision,
        )

    @mcp.tool(description="Patch one pitch field (soft draft).")
    def patch_pitch(
        actor: str,
        pitch_id: str,
        field: str,
        value: str,
    ) -> dict[str, Any]:
        return handle_patch_pitch(
            get_context(),
            actor=actor,
            pitch_id=pitch_id,
            field=field,
            value=value,
        )

    @mcp.tool(description="Create or reorder open slices with explicit backlog order.")
    def backlog_upsert(
        actor: str,
        slices: list[dict[str, Any]],
        backlog_order: list[str],
        gap_fill: bool = False,
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        return handle_backlog_upsert(
            get_context(),
            actor=actor,
            slices=slices,
            backlog_order=backlog_order,
            gap_fill=gap_fill,
            expected_revision=expected_revision,
        )

    @mcp.tool(description="List ADR summaries.")
    def adr_list(status: str | None = None) -> dict[str, Any]:
        return handle_adr_list(get_context(), status=status)

    @mcp.tool(description="Get one ADR document by id.")
    def adr_get(adr_id: str) -> dict[str, Any]:
        return handle_adr_get(get_context(), adr_id=adr_id)

    @mcp.tool(description="Unblock a blocked slice.")
    def unblock(actor: str, expected_revision: int, slice_id: str) -> dict[str, Any]:
        return handle_unblock(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            slice_id=slice_id,
        )

    @mcp.tool(description="Human-only escape hatch to repair conflict dirty state.")
    def fix_tree(
        actor: str,
        expected_revision: int | None = None,
        force_sor: bool = True,
    ) -> dict[str, Any]:
        return handle_fix_tree(
            get_context(),
            actor=actor,
            expected_revision=expected_revision,
            force_sor=force_sor,
        )

    @mcp.tool(description="Create a supporting issue (bug|change|feature).")
    def issue_create(
        type: str,
        title: str,
        actor: str,
        description: str = "",
        session_id: str | None = None,
        target_release: str | None = None,
    ) -> dict[str, Any]:
        return handle_issue_create(
            get_context(),
            type=type,
            title=title,
            description=description,
            actor=actor,
            session_id=session_id,
            target_release=target_release,
        )

    @mcp.tool(description="List supporting issues with optional type/status filters.")
    def issue_list(
        type: str | None = None,
        status: str | None = None,
        target_release: str | None = None,
        fixed_in_release: str | None = None,
    ) -> dict[str, Any]:
        return handle_issue_list(
            get_context(),
            type=type,
            status=status,
            target_release=target_release,
            fixed_in_release=fixed_in_release,
        )

    @mcp.tool(description="Get one supporting issue by id.")
    def issue_get(issue_id: str) -> dict[str, Any]:
        return handle_issue_get(get_context(), issue_id=issue_id)

    @mcp.tool(description="Accept a supporting issue (human-only).")
    def issue_accept(actor: str, issue_id: str) -> dict[str, Any]:
        return handle_issue_accept(get_context(), actor=actor, issue_id=issue_id)

    @mcp.tool(description="Complete a supporting issue (human-only).")
    def issue_complete(
        actor: str,
        issue_id: str,
        fixed_in_release: str | None = None,
    ) -> dict[str, Any]:
        return handle_issue_complete(
            get_context(),
            actor=actor,
            issue_id=issue_id,
            fixed_in_release=fixed_in_release,
        )

    return mcp


def get_server() -> MCPServer:
    global _server
    if _server is None:
        _server = create_mcp_server()
    return _server


def main() -> None:
    """Run the CircleAI stdio MCP server."""
    if "--help" in sys.argv or "-h" in sys.argv:
        print("circleai-mcp — CircleAI stdio MCP server")
        print("Usage: circleai-mcp")
        print("Run with cwd = git repo root (or set CIRCLEAI_REPO_ROOT).")
        raise SystemExit(0)
    configure_logging()
    configure_otel()
    settings = get_settings()
    if settings.database_url is None:
        print(
            "circleai-mcp: DATABASE_URL is required for the Postgres working store. "
            "Copy .env.example to .env, run docker compose and alembic upgrade head, "
            "and set DATABASE_URL in MCP env or CircleAI checkout .env.",
            file=sys.stderr,
        )
        raise SystemExit(1)
    get_logger(__name__).info("circleai_mcp_starting")
    get_server().run(transport="stdio")


if __name__ == "__main__":
    main()
