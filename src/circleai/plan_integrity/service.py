"""PlanIntegrity — Dirty machine, revision advance, and mutator transactions (C03)."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, TypeAlias

from circleai.git_sor.adapter import GitSorAdapter
from circleai.logging.configure import get_logger
from circleai.logging.otel import start_span
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.errors import MergeConflictDetected, SorCommitError
from circleai.git_sor.legacy import sor_commit, write_working_tree
from circleai.git_sor.paths import circleai_root, manifest_path, plan_path
from circleai.models.enums import Actor, DirtyReason, DirtyState, RejectionCode
from circleai.models.envelopes import RejectionEnvelope, SuccessEnvelope
from circleai.models.plan import Plan
from circleai.models.serde import load_manifest, load_plan
from circleai.models.sync import ApplyMode, FileBundleEntry
from circleai.plan_integrity.dirty import stub_work_order, transitions_blocked
from circleai.process_memory import record_escape_hatch_repair
from circleai.workspace.bundle import build_apply_envelope_fields
from circleai.workspace.hydrate import persist_bundle
from circleai.workspace.verify import VerifyStatus, verify_pending_apply

if TYPE_CHECKING:
    from circleai.workspace.store import WorkspaceStore

MutateCallback: TypeAlias = Callable[[RepoPlanBundle], None]

_WORKSPACE_REQUIRED_MESSAGE = (
    "Postgres working store required (configure DATABASE_URL); "
    "agent-apply is the only mutator path"
)

_log = get_logger("circleai.plan_integrity")


class PlanIntegrity:
    """Coordinate Dirty state, revision concurrency, and SOR durability."""

    def __init__(
        self,
        adapter: GitSorAdapter,
        *,
        workspace_store: WorkspaceStore | None = None,
    ) -> None:
        self._adapter = adapter
        self._workspace_store = workspace_store

    def apply_soft_draft(
        self,
        mutate: MutateCallback,
        *,
        action: str,
        actor: Actor | None = None,
    ) -> SuccessEnvelope | RejectionEnvelope:
        """Apply a soft draft write without SOR commit or revision bump."""
        workspace_rejection = self._require_workspace_store(actor=actor)
        if workspace_rejection is not None:
            return workspace_rejection

        self._lock_workspace_for_write()

        rejection = self._verify_before_mutator(actor=actor)
        if rejection is not None:
            return rejection

        bundle = self._load_bundle()
        if self._adapter.has_circleai_merge_conflict():
            return self._reject_merge_conflict(bundle)

        if transitions_blocked(bundle.plan):
            return self._reject_guard(
                bundle,
                message="Transitions blocked while dirty is pending or conflict",
                actor=actor,
            )

        with start_span("circleai.plan.mutate"):
            mutate(bundle)
        bundle.plan.dirty = DirtyState.DRAFT_LOCAL
        bundle.plan.dirty_reason = None
        bundle.plan.recovery = None

        return self._success_with_pending_apply(
            bundle,
            action=action,
            apply_mode=ApplyMode.SOFT_DRAFT,
        )

    def run_durable_mutator(
        self,
        *,
        action: str,
        expected_revision: int,
        mutate: MutateCallback,
        actor: Actor | None = None,
        is_retry: bool = False,
    ) -> SuccessEnvelope | RejectionEnvelope:
        """Run a durable mutator: PG working store + file_bundle for agent apply."""
        workspace_rejection = self._require_workspace_store(actor=actor)
        if workspace_rejection is not None:
            return workspace_rejection

        self._lock_workspace_for_write()

        rejection = self._verify_before_mutator(actor=actor)
        if rejection is not None:
            return rejection

        bundle = self._load_bundle()

        if self._adapter.has_circleai_merge_conflict():
            return self._reject_merge_conflict(bundle)

        if bundle.manifest.revision != expected_revision:
            return self._reject_stale_revision(bundle, expected_revision, actor=actor)

        if transitions_blocked(bundle.plan, is_retry=is_retry):
            return self._reject_guard(
                bundle,
                message="Transitions blocked while dirty is pending or conflict",
                actor=actor,
            )

        from_revision = bundle.manifest.revision
        bundle.plan.dirty = DirtyState.TRANSITION_PENDING
        bundle.plan.dirty_reason = None
        bundle.plan.recovery = None

        try:
            with start_span("circleai.plan.mutate"):
                mutate(bundle)
        except Exception as exc:
            _log.error(
                "mutator_callback_failed",
                action=action,
                from_revision=from_revision,
                exc_info=exc,
            )
            bundle.plan.dirty = DirtyState.TRANSITION_PENDING
            bundle.plan.dirty_reason = DirtyReason.TRANSITION_FAILED
            bundle.plan.recovery = self._recovery_pack(
                action=action,
                from_revision=from_revision,
            )
            self._persist_dirty_markers(bundle)
            return RejectionEnvelope(
                code=RejectionCode.GUARD_FAILED,
                message=f"Mutator callback failed: {exc}",
                actor=actor,
                revision=bundle.manifest.revision,
                dirty=bundle.plan.dirty,
                dirty_reason=bundle.plan.dirty_reason,
                work_order=stub_work_order(
                    revision=bundle.manifest.revision,
                    plan=bundle.plan,
                ),
            )

        next_revision = from_revision + 1
        bundle.plan.dirty = DirtyState.CLEAN
        bundle.plan.dirty_reason = None
        bundle.plan.recovery = None
        bundle.manifest.revision = next_revision

        return self._success_with_pending_apply(
            bundle,
            action=action,
            apply_mode=ApplyMode.DURABLE_TRANSITION,
        )

    def fix_tree(
        self,
        *,
        actor: Actor,
        expected_revision: int | None = None,
        force_sor: bool = True,
    ) -> SuccessEnvelope | RejectionEnvelope:
        """Human-only escape hatch: repair tree after conflict and return to clean."""
        if actor != Actor.HUMAN:
            bundle = self._load_bundle()
            return RejectionEnvelope(
                code=RejectionCode.ILLEGAL_ACTOR,
                message="fix_tree requires actor=human",
                actor=actor,
                revision=bundle.manifest.revision,
                dirty=bundle.plan.dirty,
                dirty_reason=bundle.plan.dirty_reason,
            )

        if self._adapter.has_circleai_merge_conflict():
            bundle = self._load_bundle()
            return RejectionEnvelope(
                code=RejectionCode.GUARD_FAILED,
                message="Merge conflict markers still present under .circleai/",
                actor=actor,
                revision=bundle.manifest.revision,
                dirty=DirtyState.CONFLICT,
                dirty_reason=DirtyReason.MERGE_CONFLICT,
                work_order=stub_work_order(
                    revision=bundle.manifest.revision,
                    plan=bundle.plan,
                ),
            )

        bundle = self._load_bundle()

        if expected_revision is not None and bundle.manifest.revision != expected_revision:
            return self._reject_stale_revision(bundle, expected_revision, actor=actor)

        if bundle.plan.dirty != DirtyState.CONFLICT:
            return RejectionEnvelope(
                code=RejectionCode.GUARD_FAILED,
                message="fix_tree requires dirty=conflict",
                actor=actor,
                revision=bundle.manifest.revision,
                dirty=bundle.plan.dirty,
                dirty_reason=bundle.plan.dirty_reason,
            )

        bundle.plan.dirty = DirtyState.CLEAN
        bundle.plan.dirty_reason = None
        bundle.plan.recovery = None
        record_escape_hatch_repair(
            bundle,
            body="Human escape-hatch repair cleared conflict state",
            payload={"actor": actor.value},
        )
        write_working_tree(self._adapter, bundle)

        if force_sor:
            from_revision = bundle.manifest.revision
            next_revision = from_revision + 1
            bundle.manifest.revision = next_revision
            write_working_tree(self._adapter, bundle)
            try:
                sha = sor_commit(self._adapter, action="fix_tree", revision=next_revision)
            except SorCommitError as exc:
                _log.error(
                    "sor_commit_failed",
                    action="fix_tree",
                    from_revision=from_revision,
                    exc_info=exc,
                )
                bundle.manifest.revision = from_revision
                bundle.plan.dirty = DirtyState.CONFLICT
                bundle.plan.dirty_reason = DirtyReason.MERGE_CONFLICT
                write_working_tree(self._adapter, bundle)
                return RejectionEnvelope(
                    code=RejectionCode.SOR_COMMIT_FAILED,
                    message=str(exc),
                    actor=actor,
                    revision=from_revision,
                    dirty=bundle.plan.dirty,
                    dirty_reason=bundle.plan.dirty_reason,
                )
            bundle.manifest.last_sor_sha = sha
            if self._workspace_store is not None:
                persist_bundle(self._workspace_store, self._adapter.root, bundle)

        return self._success(bundle)

    def _lock_workspace_for_write(self) -> None:
        assert self._workspace_store is not None
        self._workspace_store.lock_workspace_for_write(self._adapter.root)

    def _require_workspace_store(
        self,
        *,
        actor: Actor | None = None,
    ) -> RejectionEnvelope | None:
        if self._workspace_store is not None:
            return None
        bundle = self._load_bundle()
        return RejectionEnvelope(
            code=RejectionCode.GUARD_FAILED,
            message=_WORKSPACE_REQUIRED_MESSAGE,
            actor=actor,
            revision=bundle.manifest.revision,
            dirty=bundle.plan.dirty,
            dirty_reason=bundle.plan.dirty_reason,
        )

    def _success_with_pending_apply(
        self,
        bundle: RepoPlanBundle,
        *,
        action: str,
        apply_mode: ApplyMode,
    ) -> SuccessEnvelope:
        assert self._workspace_store is not None
        repo_root = self._adapter.root
        self._merge_pg_last_sor_sha(bundle)
        workspace_id = persist_bundle(self._workspace_store, repo_root, bundle)
        fields = build_apply_envelope_fields(
            bundle,
            action,
            apply_mode,
            repo_root=repo_root,
        )
        file_bundle: list[FileBundleEntry] = fields["file_bundle"]
        suggested_commit_message = fields["suggested_commit_message"]
        self._workspace_store.set_pending_apply(
            workspace_id,
            bundle_hash=fields["bundle_hash"],
            apply_mode=apply_mode.value,
            action=action,
            expected_revision_after=bundle.manifest.revision,
            suggested_commit_message=suggested_commit_message,
            files=[
                {"path": entry.path, "content": entry.content, "sha256": entry.sha256}
                for entry in file_bundle
            ],
        )
        return SuccessEnvelope(
            revision=bundle.manifest.revision,
            dirty=bundle.plan.dirty,
            dirty_reason=bundle.plan.dirty_reason,
            work_order=None,
            file_bundle=file_bundle,
            bundle_hash=fields["bundle_hash"],
            apply_mode=apply_mode,
            pending_apply=True,
            commit_reminder=fields["commit_reminder"],
            suggested_commit_message=suggested_commit_message,
        )

    def _persist_dirty_markers(self, bundle: RepoPlanBundle) -> None:
        if self._workspace_store is None:
            return
        workspace_id = persist_bundle(self._workspace_store, self._adapter.root, bundle)
        self._workspace_store.clear_pending_apply(workspace_id)

    def _merge_pg_last_sor_sha(self, bundle: RepoPlanBundle) -> None:
        if self._workspace_store is None:
            return
        workspace = self._workspace_store.find_workspace(self._adapter.root)
        if workspace is None:
            return
        manifest_row = self._workspace_store.get_manifest(workspace.id)
        if manifest_row is None or manifest_row.last_sor_sha is None:
            return
        if bundle.manifest.last_sor_sha != manifest_row.last_sor_sha:
            bundle.manifest.last_sor_sha = manifest_row.last_sor_sha

    def _verify_before_mutator(
        self,
        *,
        actor: Actor | None = None,
    ) -> RejectionEnvelope | None:
        """Verify pending bundle before mutating."""
        if self._workspace_store is None:
            return None

        outcome = verify_pending_apply(self._adapter.root, self._workspace_store)
        if outcome.status != VerifyStatus.FAILED:
            return None

        revision = self._revision_for_verify_rejection()
        recovery_plan = Plan(
            dirty=outcome.dirty or DirtyState.CONFLICT,
            dirty_reason=outcome.dirty_reason or DirtyReason.APPLY_FAILED,
            recovery=outcome.recovery,
        )
        return RejectionEnvelope(
            code=RejectionCode.GUARD_FAILED,
            message="Pending file_bundle apply verification failed",
            actor=actor,
            revision=revision,
            dirty=recovery_plan.dirty,
            dirty_reason=recovery_plan.dirty_reason,
            work_order=stub_work_order(
                revision=revision,
                plan=recovery_plan,
            ),
        )

    def _revision_for_verify_rejection(self) -> int:
        """Best-effort revision when tree may be partially applied."""
        if self._workspace_store is None:
            return 0

        workspace = self._workspace_store.find_workspace(self._adapter.root)
        if workspace is None:
            return 0

        manifest = self._workspace_store.get_manifest(workspace.id)
        if manifest is not None:
            return manifest.revision

        pending = self._workspace_store.get_pending_apply(workspace.id)
        if pending is not None and pending.expected_revision_after > 0:
            return pending.expected_revision_after - 1

        circleai = circleai_root(self._adapter.root)
        if circleai.is_dir():
            manifest_file = manifest_path(self._adapter.root)
            if manifest_file.is_file():
                return load_manifest(manifest_file.read_text(encoding="utf-8")).revision

        return 0

    def _load_bundle(self) -> RepoPlanBundle:
        circleai = circleai_root(self._adapter.root)
        if not circleai.is_dir():
            if self._workspace_store is not None:
                workspace = self._workspace_store.find_workspace(self._adapter.root)
                if workspace is not None:
                    try:
                        return self._workspace_store.load_working_bundle(self._adapter.root)
                    except Exception as exc:
                        _log.error(
                            "working_bundle_load_failed",
                            repo_root=str(self._adapter.root),
                            reason="no_circleai_dir",
                            exc_info=exc,
                        )
                        return RepoPlanBundle.empty()
            return RepoPlanBundle.empty()

        if self._adapter.has_circleai_merge_conflict():
            return self._load_bundle_despite_conflict()

        if self._workspace_store is not None:
            try:
                return self._workspace_store.load_working_bundle(self._adapter.root)
            except MergeConflictDetected:
                return self._load_bundle_despite_conflict()

        try:
            return self._adapter.load()
        except MergeConflictDetected:
            return self._load_bundle_despite_conflict()

    def _load_bundle_despite_conflict(self) -> RepoPlanBundle:
        """Load manifest/plan when conflict markers block the full adapter load."""
        manifest_file = manifest_path(self._adapter.root)
        plan_file = plan_path(self._adapter.root)
        if not manifest_file.is_file() or not plan_file.is_file():
            _log.warning(
                "conflict_bundle_load_fallback_empty",
                repo_root=str(self._adapter.root),
                manifest_present=manifest_file.is_file(),
                plan_present=plan_file.is_file(),
            )
            return RepoPlanBundle.empty()

        manifest = load_manifest(manifest_file.read_text(encoding="utf-8"))
        plan = load_plan(plan_file.read_text(encoding="utf-8"))
        return RepoPlanBundle(manifest=manifest, plan=plan)

    def _reject_merge_conflict(self, bundle: RepoPlanBundle) -> RejectionEnvelope:
        bundle.plan.dirty = DirtyState.CONFLICT
        bundle.plan.dirty_reason = DirtyReason.MERGE_CONFLICT
        self._persist_dirty_markers(bundle)
        return RejectionEnvelope(
            code=RejectionCode.GUARD_FAILED,
            message="Merge conflict markers detected under .circleai/",
            revision=bundle.manifest.revision,
            dirty=bundle.plan.dirty,
            dirty_reason=bundle.plan.dirty_reason,
            work_order=stub_work_order(
                revision=bundle.manifest.revision,
                plan=bundle.plan,
            ),
        )

    def _reject_stale_revision(
        self,
        bundle: RepoPlanBundle,
        expected_revision: int,
        *,
        actor: Actor | None = None,
    ) -> RejectionEnvelope:
        bundle.plan.dirty = DirtyState.CONFLICT
        bundle.plan.dirty_reason = DirtyReason.STALE_REVISION
        self._persist_dirty_markers(bundle)
        return RejectionEnvelope(
            code=RejectionCode.REVISION_MISMATCH,
            message=(
                f"expected_revision {expected_revision} does not match "
                f"current revision {bundle.manifest.revision}"
            ),
            actor=actor,
            revision=bundle.manifest.revision,
            dirty=bundle.plan.dirty,
            dirty_reason=bundle.plan.dirty_reason,
            work_order=stub_work_order(
                revision=bundle.manifest.revision,
                plan=bundle.plan,
            ),
        )

    def _reject_guard(
        self,
        bundle: RepoPlanBundle,
        *,
        message: str,
        actor: Actor | None = None,
    ) -> RejectionEnvelope:
        return RejectionEnvelope(
            code=RejectionCode.GUARD_FAILED,
            message=message,
            actor=actor,
            revision=bundle.manifest.revision,
            dirty=bundle.plan.dirty,
            dirty_reason=bundle.plan.dirty_reason,
            work_order=stub_work_order(
                revision=bundle.manifest.revision,
                plan=bundle.plan,
            )
            if bundle.plan.dirty != DirtyState.CLEAN
            else None,
        )

    @staticmethod
    def _recovery_pack(*, action: str, from_revision: int) -> dict[str, object]:
        return {
            "action": action,
            "from_revision": from_revision,
            "steps": [
                "Call run_durable_mutator with is_retry=True and the same expected_revision",
            ],
        }

    @staticmethod
    def _success(bundle: RepoPlanBundle) -> SuccessEnvelope:
        return SuccessEnvelope(
            revision=bundle.manifest.revision,
            dirty=bundle.plan.dirty,
            dirty_reason=bundle.plan.dirty_reason,
            work_order=None,
        )
