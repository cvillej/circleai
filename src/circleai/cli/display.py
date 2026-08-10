"""Rich display helpers for the CircleAI human CLI (C12)."""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.table import Table

console = Console()


def print_plan_state(result: dict[str, Any]) -> None:
    """Print revision and dirty state when present."""
    if "revision" in result and result["revision"] is not None:
        dirty = result.get("dirty")
        dirty_reason = result.get("dirty_reason")
        dirty_text = f"  dirty={dirty}" if dirty is not None else ""
        reason_text = f"  dirty_reason={dirty_reason}" if dirty_reason is not None else ""
        console.print(f"[dim]revision={result['revision']}{dirty_text}{reason_text}[/dim]")


def print_work_order(work_order: dict[str, Any] | None) -> None:
    """Print a WorkOrder from an orient or mutator response."""
    if work_order is None:
        console.print("[yellow]No work order.[/yellow]")
        return
    action = work_order.get("action", "?")
    rationale = work_order.get("rationale") or ""
    console.print(f"[bold]WorkOrder[/bold]  action=[cyan]{action}[/cyan]")
    if rationale:
        console.print(rationale)


def print_apply_fields(result: dict[str, Any]) -> None:
    """Print agent-apply sync fields when present on a success envelope."""
    apply_mode = result.get("apply_mode")
    if apply_mode is not None:
        console.print(f"[dim]apply_mode={apply_mode}[/dim]")
    if result.get("pending_apply"):
        console.print("[yellow]pending_apply=true[/yellow]")
    bundle_hash = result.get("bundle_hash")
    if bundle_hash is not None:
        short_hash = bundle_hash[:12] + "…" if len(bundle_hash) > 12 else bundle_hash
        console.print(f"[dim]bundle_hash={short_hash}[/dim]")
    file_bundle = result.get("file_bundle")
    if file_bundle:
        console.print(f"[dim]file_bundle={len(file_bundle)} file(s)[/dim]")
    commit_reminder = result.get("commit_reminder")
    if commit_reminder:
        console.print(f"[yellow]{commit_reminder}[/yellow]")
    suggested = result.get("suggested_commit_message")
    if suggested:
        console.print(f"[dim]suggested_commit_message={suggested}[/dim]")


def print_envelope(result: dict[str, Any]) -> None:
    """Print a RepoPlan transition envelope (success or rejection)."""
    print_plan_state(result)
    if result.get("ok") is True:
        print_apply_fields(result)
        print_work_order(result.get("work_order"))
        return
    code = result.get("code", "error")
    message = result.get("message", "Unknown error")
    console.print(f"[red]{code}[/red]: {message}")


def print_issue(issue: dict[str, Any]) -> None:
    """Print a single issue with type, status, and lifecycle dates."""
    console.print(f"[bold]{issue['id']}[/bold]  [cyan]{issue['type']}[/cyan]  {issue['status']}")
    console.print(issue["title"])
    if issue.get("description"):
        console.print(f"[dim]{issue['description']}[/dim]")
    console.print(
        f"requested={issue['requested_at']}"
        f"  accepted={issue.get('accepted_at') or '—'}"
        f"  completed={issue.get('completed_at') or '—'}"
    )
    if issue.get("reporter_actor"):
        console.print(f"[dim]reporter={issue['reporter_actor']}[/dim]")
    if issue.get("target_release"):
        console.print(f"[dim]target_release={issue['target_release']}[/dim]")
    if issue.get("fixed_in_release"):
        console.print(f"[dim]fixed_in_release={issue['fixed_in_release']}[/dim]")


def print_issue_list(issues: list[dict[str, Any]]) -> None:
    """Print issues as a Rich table."""
    if not issues:
        console.print("[yellow]No issues.[/yellow]")
        return
    table = Table("ID", "Type", "Status", "Title", "Requested", "Accepted", "Completed")
    for issue in issues:
        table.add_row(
            issue["id"][:8] + "…",
            issue["type"],
            issue["status"],
            issue["title"][:48],
            issue["requested_at"][:19],
            (issue.get("accepted_at") or "—")[:19],
            (issue.get("completed_at") or "—")[:19],
        )
    console.print(table)


def print_issue_result(result: dict[str, Any]) -> None:
    """Print an issue mutation or lookup response."""
    print_plan_state(result)
    if result.get("ok") is True:
        issue = result.get("issue")
        if issue is not None:
            print_issue(issue)
        return
    code = result.get("code", "error")
    message = result.get("message", "Unknown error")
    console.print(f"[red]{code}[/red]: {message}")
