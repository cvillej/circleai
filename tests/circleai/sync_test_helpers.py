"""Shared helpers for agent-apply tests (S11)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from circleai.git_sor import GitSorAdapter, legacy
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.models.envelopes import SuccessEnvelope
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
    """Seed or patch tree bytes without going through mutators."""
    legacy.write_working_tree(GitSorAdapter(repo_root=repo), bundle)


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
    """Sync Postgres working store from the repo tree after legacy tree writes."""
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
