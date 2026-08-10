"""Repo working-tree context for TransitionApi (C11)."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from circleai.config import CircleAISettings, get_settings, load_settings
from circleai.git_sor.adapter import GitSorAdapter
from circleai.issues.db import session_scope
from circleai.plan_integrity import PlanIntegrity
from circleai.workspace.store import WorkspaceStore
from circleai.workspace.verify import agent_apply_enabled


@dataclass(frozen=True, slots=True)
class TransitionContext:
    """One working-tree writer: GitSorAdapter + PlanIntegrity."""

    adapter: GitSorAdapter
    integrity: PlanIntegrity

    @classmethod
    def from_repo(
        cls,
        repo_root: Path | str | None = None,
        *,
        settings: CircleAISettings | None = None,
    ) -> TransitionContext:
        resolved_settings = settings or get_settings()
        adapter = GitSorAdapter(repo_root=Path(repo_root) if repo_root else None, settings=resolved_settings)
        return cls(adapter=adapter, integrity=PlanIntegrity(adapter))

    @classmethod
    def from_settings(cls, settings: CircleAISettings) -> TransitionContext:
        return cls.from_repo(settings=settings)


@contextmanager
def workspace_orient_scope(
    ctx: TransitionContext,
) -> Generator[WorkspaceStore | None, None, None]:
    """Yield WorkspaceStore for orient when agent-apply and DB are configured."""
    settings = get_settings()
    if agent_apply_enabled() and settings.database_url is not None:
        with session_scope(settings.database_url) as session:
            yield WorkspaceStore(session)
    else:
        yield None


@contextmanager
def workspace_integrity_scope(
    ctx: TransitionContext,
) -> Generator[PlanIntegrity, None, None]:
    """Yield PlanIntegrity with PG working store when agent-apply and DB are configured."""
    settings = get_settings()
    if agent_apply_enabled() and settings.database_url is not None:
        with session_scope(settings.database_url) as session:
            yield PlanIntegrity(ctx.adapter, workspace_store=WorkspaceStore(session))
    else:
        yield ctx.integrity


def create_context(
    repo_root: Path | str | None = None,
    *,
    settings: CircleAISettings | None = None,
) -> TransitionContext:
    """Build TransitionContext for the configured or supplied repo root."""
    if settings is not None:
        return TransitionContext.from_settings(settings)
    if repo_root is not None:
        return TransitionContext.from_repo(repo_root)
    return TransitionContext.from_repo()


def reset_settings_and_context(settings: CircleAISettings | None = None) -> TransitionContext:
    """Load fresh settings (optional override) and return a new context."""
    from circleai.config import reset_settings_cache

    reset_settings_cache()
    resolved = settings or load_settings()
    return TransitionContext.from_settings(resolved)
