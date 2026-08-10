"""Handler-level tests for Issues MCP tools (C11b)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from circleai.issues.service import IssuesService
from circleai.models import RejectionCode
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import (
    handle_issue_accept,
    handle_issue_complete,
    handle_issue_create,
    handle_issue_list,
    handle_orient,
)
from circleai.transition_api.server import get_server
from circleai.workspace.store import WorkspaceStore
from sync_test_helpers import seed_sor


def _seed_sor(repo: Path, workspace_store: WorkspaceStore) -> TransitionContext:
    integrity = seed_sor(repo, workspace_store)
    return TransitionContext(adapter=integrity._adapter, integrity=integrity)


def test_agent_issue_create_and_list(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    ctx = _seed_sor(temp_git_repo, workspace_store)

    create_result = handle_issue_create(
        ctx,
        type="bug",
        title="Login fails",
        description="500 on submit",
        actor="agent",
        session_id="sess-abc",
    )

    assert create_result["ok"] is True
    assert create_result["issue"]["status"] == "requested"
    assert create_result["issue"]["type"] == "bug"
    assert create_result["issue"]["reporter_actor"] == "agent"
    assert create_result["issue"]["reporter_session_id"] == "sess-abc"
    issue_id = create_result["issue"]["id"]

    list_result = handle_issue_list(ctx, status="requested")

    assert list_result["ok"] is True
    assert any(item["id"] == issue_id for item in list_result["issues"])


def test_agent_cannot_accept_or_complete(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    ctx = _seed_sor(temp_git_repo, workspace_store)
    create_result = handle_issue_create(
        ctx,
        type="change",
        title="Rename setting",
        actor="agent",
    )
    issue_id = create_result["issue"]["id"]

    accept_result = handle_issue_accept(ctx, actor="agent", issue_id=issue_id)
    assert accept_result["ok"] is False
    assert accept_result["code"] == RejectionCode.ILLEGAL_ACTOR.value

    complete_result = handle_issue_complete(ctx, actor="agent", issue_id=issue_id)
    assert complete_result["ok"] is False
    assert complete_result["code"] == RejectionCode.ILLEGAL_ACTOR.value


def test_human_accept_and_complete_lifecycle(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    ctx = _seed_sor(temp_git_repo, workspace_store)
    create_result = handle_issue_create(
        ctx,
        type="feature",
        title="Dark mode",
        actor="agent",
    )
    issue_id = create_result["issue"]["id"]

    accept_result = handle_issue_accept(ctx, actor="human", issue_id=issue_id)
    assert accept_result["ok"] is True
    assert accept_result["issue"]["status"] == "accepted"
    assert accept_result["issue"]["accepted_at"] is not None

    complete_result = handle_issue_complete(ctx, actor="human", issue_id=issue_id)
    assert complete_result["ok"] is True
    assert complete_result["issue"]["status"] == "completed"
    assert complete_result["issue"]["completed_at"] is not None


def test_invalid_type_rejected(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
    db_session: Session,
) -> None:
    ctx = _seed_sor(temp_git_repo, workspace_store)

    result = handle_issue_create(
        ctx,
        type="hotfix",
        title="Bad type",
        actor="agent",
    )

    assert result["ok"] is False
    assert result["code"] == "invalid_issue_type"


def test_issues_unavailable_orient_still_works(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    ctx = _seed_sor(temp_git_repo, workspace_store)

    with patch.object(
        IssuesService,
        "create",
        side_effect=OperationalError("statement", {}, Exception("db unavailable")),
    ):
        issue_result = handle_issue_create(
            ctx,
            type="bug",
            title="Broken DB",
            actor="agent",
        )
        assert issue_result["ok"] is False
        assert issue_result["code"] == "issues_unavailable"

    orient_result = handle_orient(ctx)
    assert orient_result["ok"] is True
    assert orient_result["work_order"] is not None


def test_mcp_server_registers_issue_tools() -> None:
    server = get_server()
    tool_names = {tool.name for tool in server._tool_manager.list_tools()}
    assert {
        "issue_create",
        "issue_list",
        "issue_get",
        "issue_accept",
        "issue_complete",
    }.issubset(tool_names)
