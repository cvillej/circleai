"""CLI entry for commit-msg hook and CI checks (C13)."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from circleai.git_sor.adapter import GitSorAdapter
from circleai.host_enforcement.git_ctx import (
    find_git_toplevel,
    get_commit_files,
    get_commit_message,
    get_staged_files,
    read_commit_message_file,
)
from circleai.host_enforcement.policy import PolicyResult, validate_commit_policy
from circleai.logging import configure_logging, get_logger

logger = get_logger(__name__)


def _print_hook_error(message: str) -> None:
    print(f"circleai-hook: {message}", file=sys.stderr)


def run_validation(
    *,
    repo_root: Path,
    message: str,
    changed_files: list[str],
) -> PolicyResult:
    """Load RepoPlan and validate commit policy."""
    plan = None
    if (repo_root / ".circleai").is_dir():
        adapter = GitSorAdapter(repo_root=repo_root)
        try:
            plan = adapter.load().plan
        except Exception as exc:  # noqa: BLE001 — hook should surface load failures
            logger.error(
                "host_enforcement_plan_load_failed",
                exc_info=exc,
                message=f"failed to load RepoPlan: {exc}",
            )
            return PolicyResult(
                ok=False,
                code="plan_load_failed",
                message=f"failed to load RepoPlan: {exc}",
            )

    return validate_commit_policy(
        message=message,
        changed_files=changed_files,
        plan=plan,
    )


def main(argv: list[str] | None = None) -> int:
    """Validate a commit for trailer/hygiene policy; exit 0 allow / 1 reject."""
    configure_logging()

    parser = argparse.ArgumentParser(
        prog="circleai-hook",
        description="CircleAI host enforcement — trailer and hygiene commit policy.",
    )
    parser.add_argument(
        "commit_msg_file",
        nargs="?",
        help="Path to commit message file (commit-msg hook mode).",
    )
    parser.add_argument(
        "--commit",
        dest="commit_sha",
        help="Validate an existing commit SHA (CI mode).",
    )
    parser.add_argument(
        "--repo",
        dest="repo_root",
        help="Git repository root (default: detected from cwd).",
    )
    args = parser.parse_args(argv)

    try:
        repo_root = Path(args.repo_root) if args.repo_root else find_git_toplevel()
    except RuntimeError as exc:
        message = str(exc)
        _print_hook_error(message)
        logger.warning("host_enforcement_context_error", message=message)
        return 1

    try:
        if args.commit_sha:
            message = get_commit_message(repo_root, args.commit_sha)
            changed_files = get_commit_files(repo_root, args.commit_sha)
        elif args.commit_msg_file:
            message = read_commit_message_file(Path(args.commit_msg_file))
            changed_files = get_staged_files(repo_root)
        else:
            parser.error("provide commit_msg_file (hook mode) or --commit (CI mode)")
            return 2
    except RuntimeError as exc:
        message = str(exc)
        _print_hook_error(message)
        logger.warning("host_enforcement_context_error", message=message)
        return 1

    result = run_validation(
        repo_root=repo_root,
        message=message,
        changed_files=changed_files,
    )
    if not result.ok:
        _print_hook_error(result.message)
        logger.warning(
            "host_enforcement_rejected",
            code=result.code,
            message=result.message,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
