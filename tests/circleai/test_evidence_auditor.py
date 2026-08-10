"""Unit tests for EvidenceAuditor git evidence and Policy A checks (T03)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from circleai.execution import suggested_trailer
from circleai.git_sor.adapter import GitSorAdapter
from circleai.models.enums import SliceState
from circleai.plan_audit import EvidenceAuditor
from circleai.transition_api.handlers import (
    handle_arm_dispatch,
    handle_complete_slice,
    handle_start_slice,
)
from circleai.workspace.store import WorkspaceStore
from contract_helpers import (
    finish as finish_handler,
    git_head_sha,
    product_commit,
    seed_active_pitch,
    seed_backlog,
    seed_sor,
)
from sync_test_helpers import rehydrate_store, write_tree_legacy


def _load(repo: Path):
    return GitSorAdapter(repo).load()


def _write(repo: Path, store: WorkspaceStore, bundle) -> None:
    write_tree_legacy(repo, bundle)
    rehydrate_store(repo, store)


def _checks(report) -> set[str]:
    return {v.check for v in report.violations}


def _complete_one_slice_handshake(repo: Path, store: WorkspaceStore):
    context = seed_sor(repo, store)
    seed_active_pitch(context, store)
    seed_backlog(context, store)
    revision = context.integrity._load_bundle().manifest.revision

    arm_result = handle_arm_dispatch(context, actor="human", expected_revision=revision)
    finish_handler(context, store, arm_result)
    assert arm_result["ok"] is True
    revision = arm_result["revision"]

    start_result = handle_start_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(context, store, start_result)
    assert start_result["ok"] is True
    revision = start_result["revision"]

    product_sha = product_commit(repo, "s1")
    complete_result = handle_complete_slice(
        context,
        actor="agent",
        expected_revision=revision,
        slice_id="s1",
        session_id="agent-1",
    )
    finish_handler(context, store, complete_result)
    assert complete_result["ok"] is True
    return context, product_sha


def test_seeded_plan_without_done_slices_is_clean(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)
    bundle = _load(temp_git_repo)

    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert report.ok


def test_handshake_passes_evidence_audit(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    _complete_one_slice_handshake(temp_git_repo, workspace_store)
    bundle = _load(temp_git_repo)

    assert bundle.plan.slices["s1"].state == SliceState.DONE
    assert bundle.plan.slices["s1"].evidence_sha is not None

    EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).assert_clean()


def test_wrong_trailer_fails_done_slice_evidence(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    _complete_one_slice_handshake(temp_git_repo, workspace_store)
    bundle = _load(temp_git_repo)

    src = temp_git_repo / "src"
    src.mkdir(exist_ok=True)
    (src / "bad.py").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/bad.py"], cwd=temp_git_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", f"wrong trailer\n\n{suggested_trailer('s2')}"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )
    wrong_sha = git_head_sha(temp_git_repo)

    bundle.plan.slices["s1"].evidence_sha = wrong_sha
    _write(temp_git_repo, workspace_store, bundle)

    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert not report.ok
    assert "done_slice_evidence" in _checks(report)


def test_missing_trailer_fails_done_slice_evidence(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    _complete_one_slice_handshake(temp_git_repo, workspace_store)
    bundle = _load(temp_git_repo)

    src = temp_git_repo / "src"
    (src / "notrail.py").write_text("y\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/notrail.py"], cwd=temp_git_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "no trailer here"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )
    no_trailer_sha = git_head_sha(temp_git_repo)

    bundle.plan.slices["s1"].evidence_sha = no_trailer_sha
    _write(temp_git_repo, workspace_store, bundle)

    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert not report.ok
    assert "done_slice_evidence" in _checks(report)


def test_folded_sor_into_product_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    _complete_one_slice_handshake(temp_git_repo, workspace_store)
    bundle = _load(temp_git_repo)
    original_evidence = bundle.plan.slices["s1"].evidence_sha
    assert original_evidence is not None

    plan_file = temp_git_repo / ".circleai" / "plan.json"
    plan_file.write_text(plan_file.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    src = temp_git_repo / "src"
    (src / "folded.py").write_text("fold\n", encoding="utf-8")
    subprocess.run(
        ["git", "add", ".circleai/plan.json", "src/folded.py"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [
            "git",
            "commit",
            "-m",
            f"folded product and sor\n\n{suggested_trailer('s1')}",
        ],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )
    folded_sha = git_head_sha(temp_git_repo)

    bundle.plan.slices["s1"].evidence_sha = folded_sha
    _write(temp_git_repo, workspace_store, bundle)

    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert not report.ok
    checks = _checks(report)
    assert "done_slice_evidence" in checks or "policy_a_separate_sor" in checks


def test_invalid_last_sor_sha_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)
    seed_backlog(context, workspace_store)
    bundle = _load(temp_git_repo)

    bundle.manifest.last_sor_sha = "deadbeefdeadbeefdeadbeefdeadbeefdeadbeef"
    _write(temp_git_repo, workspace_store, bundle)

    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert not report.ok
    assert "last_sor_sha_valid" in _checks(report)


def test_last_sor_sha_without_circleai_touch_fails(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    context = seed_sor(temp_git_repo, workspace_store)
    seed_active_pitch(context, workspace_store)
    bundle = _load(temp_git_repo)

    readme = temp_git_repo / "README.md"
    readme.write_text("# updated\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=temp_git_repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "product only"], cwd=temp_git_repo, check=True, capture_output=True)
    product_only_sha = git_head_sha(temp_git_repo)

    bundle.manifest.last_sor_sha = product_only_sha
    _write(temp_git_repo, workspace_store, bundle)

    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert not report.ok
    assert "last_sor_sha_valid" in _checks(report)


def test_valid_last_sor_sha_passes(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    _complete_one_slice_handshake(temp_git_repo, workspace_store)
    bundle = _load(temp_git_repo)

    sor_sha = git_head_sha(temp_git_repo)
    bundle.manifest.last_sor_sha = sor_sha
    _write(temp_git_repo, workspace_store, bundle)

    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert report.ok


def test_unset_last_sor_sha_ok_when_head_is_sor(
    temp_git_repo: Path,
    workspace_store: WorkspaceStore,
) -> None:
    seed_sor(temp_git_repo, workspace_store)
    bundle = _load(temp_git_repo)
    assert git_head_sha(temp_git_repo)  # HEAD is a SOR commit after seed

    bundle.manifest.last_sor_sha = None
    report = EvidenceAuditor(temp_git_repo, bundle.plan, bundle.manifest).audit()
    assert report.ok
    assert "last_sor_sha_valid" not in _checks(report)
