"""Shared helpers for agent-apply tests (S11)."""

from __future__ import annotations

import hashlib
import os
import subprocess
from pathlib import Path
from typing import Any

from circleai.git_sor import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.git_sor.errors import SorCommitError
from circleai.git_sor.paths import (
    adr_path,
    approval_path,
    circleai_root,
    decision_filename,
    decision_path,
    manifest_path,
    pitch_path,
    plan_path,
    relative_circleai_path,
)
from circleai.models.envelopes import SuccessEnvelope
from circleai.models.manifest import ManifestIndexes
from circleai.models.serde import (
    dump_adr_document,
    dump_approval,
    dump_decision_entry,
    dump_manifest,
    dump_pitch_document,
    dump_plan,
)
from circleai.models.sync import ApplyMode
from circleai.plan_integrity import PlanIntegrity
from circleai.workspace.apply import apply_dict_file_bundle, apply_envelope_file_bundle
from circleai.workspace.store import WorkspaceStore
from circleai.workspace.verify import VerifyStatus, verify_pending_apply


def commit_readme(repo: Path) -> None:
    readme = repo / "README.md"
    readme.write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def integrity_with_store(repo: Path, store: WorkspaceStore) -> PlanIntegrity:
    return PlanIntegrity(GitSorAdapter(repo_root=repo), workspace_store=store)


def write_tree_legacy(repo: Path, bundle: RepoPlanBundle) -> None:
    """Seed or patch ``.circleai/`` tree bytes in tests without going through mutators."""
    adapter = GitSorAdapter(repo_root=repo)
    repo_root = adapter.root
    circleai = circleai_root(repo_root)
    circleai.mkdir(parents=True, exist_ok=True)
    for subdir in ("pitches", "approvals", "adrs", "decisions"):
        (circleai / subdir).mkdir(parents=True, exist_ok=True)

    written_paths: list[Path] = []

    plan_file = plan_path(repo_root)
    plan_file.write_text(dump_plan(bundle.plan), encoding="utf-8")
    written_paths.append(plan_file)

    for pitch_id, doc in sorted(bundle.pitches.items()):
        path = pitch_path(repo_root, pitch_id)
        path.write_text(dump_pitch_document(doc), encoding="utf-8")
        written_paths.append(path)

    for approval_id, approval in sorted(bundle.approvals.items()):
        path = approval_path(repo_root, approval_id)
        path.write_text(dump_approval(approval), encoding="utf-8")
        written_paths.append(path)

    for adr_id, doc in sorted(bundle.adrs.items()):
        path = adr_path(repo_root, adr_id)
        path.write_text(dump_adr_document(doc), encoding="utf-8")
        written_paths.append(path)

    for entry_id, entry in sorted(bundle.decisions.items()):
        filename = decision_filename(entry_id, entry.at)
        path = decision_path(repo_root, filename)
        path.write_text(dump_decision_entry(entry), encoding="utf-8")
        written_paths.append(path)

    content_hashes = {
        relative_circleai_path(path, repo_root): _sha256_file(path)
        for path in written_paths
    }

    bundle.manifest.content_hashes = content_hashes
    bundle.manifest.indexes = ManifestIndexes(
        pitch_ids=sorted(bundle.pitches.keys()),
        approval_ids=sorted(bundle.approvals.keys()),
        adr_ids=sorted(bundle.adrs.keys()),
        decision_ids=sorted(bundle.decisions.keys()),
    )

    manifest_file = manifest_path(repo_root)
    manifest_file.write_text(dump_manifest(bundle.manifest), encoding="utf-8")


def sor_commit_legacy(
    repo: Path,
    *,
    action: str,
    revision: int,
) -> str:
    """Create one SOR git commit in tests after ``write_tree_legacy``."""
    adapter = GitSorAdapter(repo_root=repo)
    settings = adapter._settings  # noqa: SLF001 — test helper mirrors prior legacy behavior
    message = f"circleai: {action} [{revision}]"
    env = os.environ.copy()
    env["GIT_COMMITTER_NAME"] = settings.git_committer_name
    env["GIT_COMMITTER_EMAIL"] = settings.git_committer_email
    env["GIT_AUTHOR_NAME"] = settings.git_committer_name
    env["GIT_AUTHOR_EMAIL"] = settings.git_committer_email

    add_result = _run_git(adapter, ["add", "--", ".circleai"], env=env)
    if add_result.returncode != 0:
        raise SorCommitError(
            "git add failed for .circleai/",
            stderr=add_result.stderr,
        )

    commit_result = _run_git(adapter, ["commit", "-m", message], env=env)
    if commit_result.returncode != 0:
        raise SorCommitError(
            "git commit failed for SOR transition",
            stderr=commit_result.stderr,
        )

    sha_result = _run_git(adapter, ["rev-parse", "HEAD"], env=env)
    if sha_result.returncode != 0:
        raise SorCommitError(
            "git rev-parse HEAD failed after SOR commit",
            stderr=sha_result.stderr,
        )
    return sha_result.stdout.strip()


def _run_git(
    adapter: GitSorAdapter,
    args: list[str],
    *,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=adapter.root,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    digest.update(path.read_bytes())
    return digest.hexdigest()


def apply_envelope(repo: Path, envelope: SuccessEnvelope) -> None:
    apply_envelope_file_bundle(repo, envelope)


def finish_envelope(
    repo: Path,
    store: WorkspaceStore,
    envelope: SuccessEnvelope | dict[str, Any],
) -> None:
    """Apply file_bundle bytes, verify, and commit SOR when durable."""
    if isinstance(envelope, dict):
        if not envelope.get("ok"):
            return
        apply_dict_file_bundle(repo, envelope)
        outcome = verify_pending_apply(repo, store)
        assert outcome.status in {VerifyStatus.CLEARED, VerifyStatus.NOOP}
        if envelope.get("apply_mode") == ApplyMode.DURABLE_TRANSITION.value:
            message = envelope.get("suggested_commit_message")
            if message:
                _commit_circleai(repo, message)
        store.commit()
        return

    if not envelope.ok:
        return
    if envelope.file_bundle:
        apply_envelope(repo, envelope)
    outcome = verify_pending_apply(repo, store)
    assert outcome.status in {VerifyStatus.CLEARED, VerifyStatus.NOOP}
    if envelope.apply_mode == ApplyMode.DURABLE_TRANSITION and envelope.suggested_commit_message:
        _commit_circleai(repo, envelope.suggested_commit_message)
    store.commit()


def finish_mutator(
    repo: Path,
    store: WorkspaceStore,
    result: SuccessEnvelope | dict[str, Any],
) -> None:
    """Alias for finish_envelope."""
    finish_envelope(repo, store, result)


def finish(
    repo: Path,
    store: WorkspaceStore,
    result: SuccessEnvelope | dict[str, Any],
) -> SuccessEnvelope | dict[str, Any]:
    """Apply file_bundle bytes, verify, commit SOR; return result for chaining."""
    finish_envelope(repo, store, result)
    return result


def seed_sor(repo: Path, store: WorkspaceStore) -> PlanIntegrity:
    """Initialize SOR revision 1 via agent-apply."""
    commit_readme(repo)
    integrity = integrity_with_store(repo, store)
    result = integrity.run_durable_mutator(
        action="seed",
        expected_revision=0,
        mutate=lambda _bundle: None,
    )
    assert result.ok is True
    finish_envelope(repo, store, result)
    return integrity


def _commit_circleai(repo: Path, message: str) -> str:
    subprocess.run(["git", "add", ".circleai"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", message],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    return subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def full_pitch_fields():
    from circleai.betting import PitchFields

    return PitchFields(
        problem="Users cannot log in",
        approach="Add OAuth",
        rabbit_holes="Third-party rate limits",
        no_gos="No social login",
        done_when="Login works in staging",
    )


def seed_shaped_pitch(
    repo: Path,
    store: WorkspaceStore,
    integrity: PlanIntegrity,
    pitch_id: str = "p1",
) -> int:
    from circleai.betting import pitch_mark_shaped, pitch_upsert

    finish(
        repo,
        store,
        pitch_upsert(
            integrity,
            pitch_id=pitch_id,
            queue_position=0,
            fields=full_pitch_fields(),
        ),
    )
    result = finish(
        repo,
        store,
        pitch_mark_shaped(integrity, pitch_id=pitch_id, expected_revision=1),
    )
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def rehydrate_store(repo: Path, store: WorkspaceStore) -> None:
    """Sync Postgres working store from the repo tree after test tree writes."""
    store.rehydrate_from_repo(repo)


def seed_active_pitch(
    repo: Path,
    store: WorkspaceStore,
    integrity: PlanIntegrity,
    pitch_id: str = "p1",
) -> int:
    from circleai.consent import propose_gate, resolve_gate
    from circleai.models import Actor, ApprovalKind, BetResolution, DispatchState

    revision = seed_shaped_pitch(repo, store, integrity, pitch_id)
    result = finish(
        repo,
        store,
        propose_gate(
            integrity,
            kind=ApprovalKind.BET,
            expected_revision=revision,
            actor=Actor.AGENT,
            approval_id="bet-1",
            target_pitch_id=pitch_id,
        ),
    )
    assert result.ok is True
    revision = integrity._load_bundle().manifest.revision
    result = finish(
        repo,
        store,
        resolve_gate(
            integrity,
            approval_id="bet-1",
            resolution=BetResolution.APPROVE,
            expected_revision=revision,
            actor=Actor.HUMAN,
        ),
    )
    assert result.ok is True
    bundle = integrity._load_bundle()
    assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    return bundle.manifest.revision
