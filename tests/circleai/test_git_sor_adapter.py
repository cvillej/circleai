"""Tests for GitSorAdapter load/write/SOR commit behavior."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from circleai.git_sor import (
    GitSorAdapter,
    MergeConflictDetected,
    RepoPlanBundle,
    SorCommitError,
)
from circleai.models import (
    Actor,
    Approval,
    ApprovalKind,
    ApprovalStatus,
    PitchDocument,
    PitchState,
    empty_repo_plan,
)
from circleai.models.factory import empty_repo_plan as factory_empty
from circleai.models.plan import Pitch
from sync_test_helpers import sor_commit_legacy, write_tree_legacy


def _sample_bundle() -> RepoPlanBundle:
    manifest, plan = factory_empty()
    plan.pitch_queue = ["p1"]
    plan.pitches = {
        "p1": Pitch(
            state=PitchState.SHAPED,
            queue_position=0,
            problem="Slow builds",
            approach="Cache dependencies",
        )
    }
    plan.approvals_index = ["ap1"]
    pitches = {
        "p1": PitchDocument(
            id="p1",
            state=PitchState.SHAPED,
            queue_position=0,
            problem="Slow builds",
            approach="Cache dependencies",
        )
    }
    approvals = {
        "ap1": Approval(
            id="ap1",
            kind=ApprovalKind.BET,
            status=ApprovalStatus.PENDING,
            target_pitch_id="p1",
            proposer_actor=Actor.AGENT,
        )
    }
    return RepoPlanBundle(
        manifest=manifest,
        plan=plan,
        pitches=pitches,
        approvals=approvals,
    )


def _commit_readme(repo: Path) -> None:
    readme = repo / "README.md"
    readme.write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "init"],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_load_returns_empty_when_circleai_missing(temp_git_repo: Path) -> None:
    adapter = GitSorAdapter(temp_git_repo)
    bundle = adapter.load()
    empty_manifest, empty_plan = empty_repo_plan()
    assert bundle.manifest == empty_manifest
    assert bundle.plan == empty_plan
    assert bundle.pitches == {}
    assert bundle.approvals == {}


def test_write_load_roundtrip(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    adapter = GitSorAdapter(temp_git_repo)
    bundle = _sample_bundle()

    write_tree_legacy(temp_git_repo, bundle)
    reloaded = adapter.load()

    assert reloaded.plan == bundle.plan
    assert reloaded.pitches == bundle.pitches
    assert reloaded.approvals == bundle.approvals
    assert reloaded.manifest.revision == bundle.manifest.revision
    assert reloaded.manifest.content_hashes == bundle.manifest.content_hashes
    assert reloaded.manifest.indexes.pitch_ids == ["p1"]
    assert reloaded.manifest.indexes.approval_ids == ["ap1"]


def test_sor_commit_single_commit_under_circleai(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    adapter = GitSorAdapter(temp_git_repo)
    before_count = int(
        subprocess.run(
            ["git", "rev-list", "--count", "HEAD"],
            cwd=temp_git_repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    )

    bundle = _sample_bundle()
    write_tree_legacy(temp_git_repo, bundle)
    sha = sor_commit_legacy(temp_git_repo, action="init", revision=0)

    after_count = int(
        subprocess.run(
            ["git", "rev-list", "--count", "HEAD"],
            cwd=temp_git_repo,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
    )
    assert after_count == before_count + 1
    assert len(sha) == 40

    log = subprocess.run(
        ["git", "log", "-1", "--format=%s"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert log == "circleai: init [0]"

    show = subprocess.run(
        ["git", "show", "--name-only", "--format=", "HEAD"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip().splitlines()
    assert show
    assert all(path.startswith(".circleai/") for path in show)


def test_sor_commit_after_write_reload_equals(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    adapter = GitSorAdapter(temp_git_repo)
    bundle = _sample_bundle()
    write_tree_legacy(temp_git_repo, bundle)
    sor_commit_legacy(temp_git_repo, action="init", revision=0)

    reloaded = adapter.load()
    assert reloaded.plan == bundle.plan
    assert reloaded.pitches == bundle.pitches
    assert reloaded.approvals == bundle.approvals


def test_sor_commit_fails_when_nothing_to_commit(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    adapter = GitSorAdapter(temp_git_repo)
    with pytest.raises(SorCommitError):
        sor_commit_legacy(temp_git_repo, action="noop", revision=0)


def test_merge_conflict_detection_and_load_refuses(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    circleai = temp_git_repo / ".circleai"
    circleai.mkdir()
    (circleai / "plan.json").write_text('{"dirty": "<<<<<<< HEAD\n', encoding="utf-8")

    adapter = GitSorAdapter(temp_git_repo)
    assert adapter.has_circleai_merge_conflict() is True
    with pytest.raises(MergeConflictDetected):
        adapter.load()


def test_repo_root_ctor_override(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    nested = temp_git_repo / "nested" / "deep"
    nested.mkdir(parents=True)
    adapter = GitSorAdapter(temp_git_repo)
    assert adapter.root == temp_git_repo.resolve()

    nested_adapter = GitSorAdapter(temp_git_repo)
    assert nested_adapter.root == temp_git_repo.resolve()


def test_unpushed_commits_empty_without_upstream(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    adapter = GitSorAdapter(temp_git_repo)
    assert adapter.unpushed_commit_shas() == []


def test_write_does_not_modify_product_files(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    readme = temp_git_repo / "README.md"
    before = readme.read_text(encoding="utf-8")

    adapter = GitSorAdapter(temp_git_repo)
    write_tree_legacy(temp_git_repo, _sample_bundle())

    assert readme.read_text(encoding="utf-8") == before


def test_decision_roundtrip_via_adapter(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    manifest, plan = factory_empty()
    entry_at = datetime(2026, 8, 10, 12, 0, 0, tzinfo=UTC)
    from circleai.models import DecisionEntry

    bundle = RepoPlanBundle(
        manifest=manifest,
        plan=plan,
        decisions={
            "d1": DecisionEntry(
                id="d1",
                event_type="arm_dispatch",
                at=entry_at,
                body="Human armed dispatch.",
            )
        },
    )
    adapter = GitSorAdapter(temp_git_repo)
    write_tree_legacy(temp_git_repo, bundle)
    reloaded = adapter.load()
    assert reloaded.decisions["d1"] == bundle.decisions["d1"]
