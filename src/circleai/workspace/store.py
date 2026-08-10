from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from circleai.git_sor.adapter import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.workspace.hydrate import (
    bundle_from_workspace,
    log_rehydrated_from_repo,
    persist_bundle,
)
from circleai.workspace.models import (
    PendingApply,
    RepoWorkspace,
    WorkingDocument,
    WorkingManifest,
    WorkingPlan,
)


def normalize_repo_root(repo_root: str | Path) -> str:
    """Return absolute, resolved repo root path for stable PG keys."""
    return str(Path(repo_root).resolve())


class WorkspaceStore:
    """Postgres working store CRUD and git hydrate/rehydrate (S02–S03)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def commit(self) -> None:
        """Commit pending working-store writes (tests: release locks before handler scopes)."""
        self._session.commit()

    def get_or_create_workspace(
        self,
        repo_root: str | Path,
        *,
        git_toplevel: str | None = None,
    ) -> RepoWorkspace:
        normalized = normalize_repo_root(repo_root)
        workspace = self._get_workspace_by_repo(repo_root)
        if workspace is not None:
            self._maybe_refresh_git_toplevel(workspace, git_toplevel=git_toplevel)
            return workspace

        now = datetime.now(tz=UTC)
        try:
            with self._session.begin_nested():
                workspace = RepoWorkspace(
                    id=uuid4(),
                    repo_root=normalized,
                    git_toplevel=git_toplevel,
                    created_at=now,
                    updated_at=now,
                )
                self._session.add(workspace)
                self._session.flush()
        except IntegrityError:
            workspace = self._get_workspace_by_repo(repo_root)
            if workspace is None:
                raise

        self._maybe_refresh_git_toplevel(workspace, git_toplevel=git_toplevel)
        return workspace

    def lock_workspace_for_write(
        self,
        repo_root: str | Path,
        *,
        git_toplevel: str | None = None,
    ) -> RepoWorkspace:
        """Pessimistic lock on repo_workspace for mutator writes (RM04)."""
        normalized = normalize_repo_root(repo_root)
        workspace = self._select_workspace_for_update(normalized)
        if workspace is not None:
            self._maybe_refresh_git_toplevel(workspace, git_toplevel=git_toplevel)
            return workspace

        self.get_or_create_workspace(repo_root, git_toplevel=git_toplevel)
        workspace = self._select_workspace_for_update(normalized)
        if workspace is None:
            msg = f"workspace row missing after get_or_create for {normalized}"
            raise RuntimeError(msg)
        self._maybe_refresh_git_toplevel(workspace, git_toplevel=git_toplevel)
        return workspace

    def upsert_manifest(
        self,
        workspace_id: UUID,
        *,
        revision: int,
        last_sor_sha: str | None,
        content_hashes: dict,
        indexes: dict,
        synced_at: datetime | None = None,
    ) -> WorkingManifest:
        synced = synced_at or datetime.now(tz=UTC)
        manifest = self._session.get(WorkingManifest, workspace_id)
        if manifest is None:
            manifest = WorkingManifest(
                workspace_id=workspace_id,
                revision=revision,
                last_sor_sha=last_sor_sha,
                content_hashes=content_hashes,
                indexes=indexes,
                synced_at=synced,
            )
            self._session.add(manifest)
        else:
            manifest.revision = revision
            manifest.last_sor_sha = last_sor_sha
            manifest.content_hashes = content_hashes
            manifest.indexes = indexes
            manifest.synced_at = synced
        self._session.flush()
        return manifest

    def upsert_plan(
        self,
        workspace_id: UUID,
        *,
        dirty: str,
        dirty_reason: str | None,
        recovery: dict | None,
        plan_document: dict,
        synced_at: datetime | None = None,
    ) -> WorkingPlan:
        synced = synced_at or datetime.now(tz=UTC)
        plan = self._session.get(WorkingPlan, workspace_id)
        if plan is None:
            plan = WorkingPlan(
                workspace_id=workspace_id,
                dirty=dirty,
                dirty_reason=dirty_reason,
                recovery=recovery,
                plan_document=plan_document,
                synced_at=synced,
            )
            self._session.add(plan)
        else:
            plan.dirty = dirty
            plan.dirty_reason = dirty_reason
            plan.recovery = recovery
            plan.plan_document = plan_document
            plan.synced_at = synced
        self._session.flush()
        return plan

    def upsert_documents(
        self,
        workspace_id: UUID,
        documents: list[dict],
    ) -> list[WorkingDocument]:
        """Upsert documents by relative_path; remove paths not in the provided set."""
        desired_paths = {doc["relative_path"] for doc in documents}
        existing = list(
            self._session.scalars(
                select(WorkingDocument).where(WorkingDocument.workspace_id == workspace_id)
            )
        )
        by_path = {doc.relative_path: doc for doc in existing}

        for doc_data in documents:
            path = doc_data["relative_path"]
            existing_doc = by_path.get(path)
            if existing_doc is None:
                self._session.add(
                    WorkingDocument(
                        id=uuid4(),
                        workspace_id=workspace_id,
                        doc_kind=doc_data["doc_kind"],
                        doc_id=doc_data["doc_id"],
                        relative_path=path,
                        body=doc_data["body"],
                        content_sha256=doc_data["content_sha256"],
                    )
                )
            else:
                existing_doc.doc_kind = doc_data["doc_kind"]
                existing_doc.doc_id = doc_data["doc_id"]
                existing_doc.body = doc_data["body"]
                existing_doc.content_sha256 = doc_data["content_sha256"]

        for path, doc in by_path.items():
            if path not in desired_paths:
                self._session.delete(doc)

        self._session.flush()
        return list(
            self._session.scalars(
                select(WorkingDocument)
                .where(WorkingDocument.workspace_id == workspace_id)
                .order_by(WorkingDocument.relative_path)
            )
        )

    def set_pending_apply(
        self,
        workspace_id: UUID,
        *,
        bundle_hash: str,
        apply_mode: str,
        action: str,
        expected_revision_after: int,
        suggested_commit_message: str | None,
        files: list[dict],
        created_at: datetime | None = None,
    ) -> PendingApply:
        created = created_at or datetime.now(tz=UTC)
        pending = self._session.scalar(
            select(PendingApply).where(PendingApply.workspace_id == workspace_id)
        )
        if pending is None:
            pending = PendingApply(
                id=uuid4(),
                workspace_id=workspace_id,
                bundle_hash=bundle_hash,
                apply_mode=apply_mode,
                action=action,
                expected_revision_after=expected_revision_after,
                suggested_commit_message=suggested_commit_message,
                files=files,
                created_at=created,
            )
            self._session.add(pending)
        else:
            pending.bundle_hash = bundle_hash
            pending.apply_mode = apply_mode
            pending.action = action
            pending.expected_revision_after = expected_revision_after
            pending.suggested_commit_message = suggested_commit_message
            pending.files = files
            pending.created_at = created
        self._session.flush()
        return pending

    def clear_pending_apply(self, workspace_id: UUID) -> None:
        self._session.execute(
            delete(PendingApply).where(PendingApply.workspace_id == workspace_id)
        )
        self._session.flush()

    def get_pending_apply(self, workspace_id: UUID) -> PendingApply | None:
        return self._session.scalar(
            select(PendingApply).where(PendingApply.workspace_id == workspace_id)
        )

    def get_manifest(self, workspace_id: UUID) -> WorkingManifest | None:
        return self._session.get(WorkingManifest, workspace_id)

    def get_plan(self, workspace_id: UUID) -> WorkingPlan | None:
        return self._session.get(WorkingPlan, workspace_id)

    def list_documents(self, workspace_id: UUID) -> list[WorkingDocument]:
        return list(
            self._session.scalars(
                select(WorkingDocument)
                .where(WorkingDocument.workspace_id == workspace_id)
                .order_by(WorkingDocument.relative_path)
            )
        )

    def find_workspace(self, repo_root: str | Path) -> RepoWorkspace | None:
        """Return workspace row for repo root, or None if never registered."""
        return self._get_workspace_by_repo(repo_root)

    def _get_workspace_by_repo(self, repo_root: str | Path) -> RepoWorkspace | None:
        normalized = normalize_repo_root(repo_root)
        return self._session.scalar(
            select(RepoWorkspace).where(RepoWorkspace.repo_root == normalized)
        )

    def _select_workspace_for_update(self, normalized_repo_root: str) -> RepoWorkspace | None:
        return self._session.scalar(
            select(RepoWorkspace)
            .where(RepoWorkspace.repo_root == normalized_repo_root)
            .with_for_update()
        )

    @staticmethod
    def _maybe_refresh_git_toplevel(
        workspace: RepoWorkspace,
        *,
        git_toplevel: str | None,
    ) -> None:
        if git_toplevel is not None and workspace.git_toplevel != git_toplevel:
            workspace.git_toplevel = git_toplevel
            workspace.updated_at = datetime.now(tz=UTC)

    def hydrate_from_repo(self, repo_root: str | Path) -> RepoPlanBundle:
        """Load ``.circleai/`` from repo and upsert all PG working-store rows."""
        root = Path(repo_root)
        bundle = GitSorAdapter(root).load()
        persist_bundle(self, root, bundle)
        return bundle

    def rehydrate_from_repo(self, repo_root: str | Path) -> RepoPlanBundle:
        """Git wins: reload tree into PG and clear stale pending_apply."""
        root = Path(repo_root)
        bundle = GitSorAdapter(root).load()
        workspace_id = persist_bundle(self, root, bundle)
        self.clear_pending_apply(workspace_id)
        log_rehydrated_from_repo(normalize_repo_root(root), bundle.manifest.revision)
        return bundle

    def load_working_bundle(self, repo_root: str | Path) -> RepoPlanBundle:
        """Return PG bundle when fresh; hydrate or rehydrate from tree otherwise."""
        root = Path(repo_root)
        tree_bundle = GitSorAdapter(root).load()
        workspace = self._get_workspace_by_repo(root)
        if workspace is None:
            return self.hydrate_from_repo(root)

        manifest_row = self.get_manifest(workspace.id)
        plan_row = self.get_plan(workspace.id)
        if manifest_row is None or plan_row is None:
            return self.hydrate_from_repo(root)

        if manifest_row.revision == tree_bundle.manifest.revision:
            return bundle_from_workspace(self, workspace.id)

        if self.get_pending_apply(workspace.id) is not None:
            return bundle_from_workspace(self, workspace.id)

        return self.rehydrate_from_repo(root)
