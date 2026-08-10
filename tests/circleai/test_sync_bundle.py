"""Golden tests for RepoPlanBundle → file_bundle rendering (S04)."""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from pathlib import Path

from circleai.git_sor import GitSorAdapter, RepoPlanBundle
from circleai.models import (
    Actor,
    AdrDocument,
    AdrStatus,
    Approval,
    ApprovalKind,
    ApprovalStatus,
    DecisionEntry,
    PitchDocument,
    PitchState,
    empty_repo_plan,
)
from circleai.models.plan import Pitch
from circleai.models.sync import ApplyMode, FileBundleEntry
from circleai.workspace.bundle import build_apply_envelope_fields, render_file_bundle
from circleai.workspace.checksums import compute_bundle_hash, sha256_file_content
from sync_test_helpers import write_tree_legacy


def _empty_bundle(*, revision: int = 0) -> RepoPlanBundle:
    manifest, plan = empty_repo_plan()
    manifest.revision = revision
    return RepoPlanBundle(manifest=manifest, plan=plan)


def _sample_bundle(*, revision: int = 1) -> RepoPlanBundle:
    manifest, plan = empty_repo_plan()
    manifest.revision = revision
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
    plan.adrs_index = ["adr1"]
    return RepoPlanBundle(
        manifest=manifest,
        plan=plan,
        pitches={
            "p1": PitchDocument(
                id="p1",
                state=PitchState.SHAPED,
                queue_position=0,
                problem="Slow builds",
                approach="Cache dependencies",
            )
        },
        approvals={
            "ap1": Approval(
                id="ap1",
                kind=ApprovalKind.BET,
                status=ApprovalStatus.PENDING,
                target_pitch_id="p1",
                proposer_actor=Actor.AGENT,
            )
        },
        adrs={
            "adr1": AdrDocument(
                id="adr1",
                status=AdrStatus.ACCEPTED,
                title="Agent apply",
                context="MCP returns bundles",
                decision="Agents write SOR bytes",
                consequences="Verify on load",
            )
        },
        decisions={
            "d1": DecisionEntry(
                id="d1",
                event_type="pitch_mark_shaped",
                at=datetime(2026, 8, 10, 12, 0, 0, tzinfo=UTC),
                body="Pitch shaped for review.",
            )
        },
    )


def _tree_files(repo: Path) -> dict[str, str]:
    circleai = repo / ".circleai"
    files: dict[str, str] = {}
    for path in sorted(circleai.rglob("*")):
        if path.is_file():
            repo_relative = path.relative_to(repo).as_posix()
            files[repo_relative] = path.read_text(encoding="utf-8")
    return files


def _entries_by_path(entries: list[FileBundleEntry]) -> dict[str, FileBundleEntry]:
    return {entry.path: entry for entry in entries}


def _assert_render_matches_write_working_tree(
    repo: Path,
    bundle_factory,
    *,
    revision: int = 0,
) -> None:
    adapter = GitSorAdapter(repo)
    write_bundle = bundle_factory(revision=revision)
    write_tree_legacy(repo, write_bundle)
    tree_files = _tree_files(repo)

    render_bundle = bundle_factory(revision=revision)
    entries = render_file_bundle(render_bundle, repo)
    rendered = _entries_by_path(entries)

    assert set(rendered) == set(tree_files)
    for path, content in tree_files.items():
        entry = rendered[path]
        assert entry.content == content
        assert entry.sha256 == sha256_file_content(content)

    assert render_bundle.manifest.content_hashes == write_bundle.manifest.content_hashes
    assert render_bundle.manifest.indexes == write_bundle.manifest.indexes


def test_render_empty_bundle_matches_write_working_tree(temp_git_repo: Path) -> None:
    _assert_render_matches_write_working_tree(temp_git_repo, _empty_bundle)


def test_render_sample_bundle_matches_write_working_tree(temp_git_repo: Path) -> None:
    _assert_render_matches_write_working_tree(temp_git_repo, _sample_bundle, revision=3)


def test_manifest_content_hashes_use_circleai_relative_keys(temp_git_repo: Path) -> None:
    bundle = _sample_bundle()
    render_file_bundle(bundle, temp_git_repo)

    assert bundle.manifest.content_hashes
    for key in bundle.manifest.content_hashes:
        assert not key.startswith(".circleai/")
        assert key in {
            "plan.json",
            "pitches/p1.md",
            "approvals/ap1.json",
            "adrs/adr1.md",
        } or key.startswith("decisions/")

    entries = render_file_bundle(copy.deepcopy(_sample_bundle()), temp_git_repo)
    for entry in entries:
        assert entry.path.startswith(".circleai/")


def test_build_apply_envelope_fields_soft_draft(temp_git_repo: Path) -> None:
    bundle = _sample_bundle(revision=2)
    fields = build_apply_envelope_fields(
        bundle,
        "pitch_upsert",
        ApplyMode.SOFT_DRAFT,
        repo_root=temp_git_repo,
    )

    assert fields["suggested_commit_message"] is None
    assert "No SOR commit required yet." in fields["commit_reminder"]
    assert fields["file_bundle"]
    assert fields["bundle_hash"] == compute_bundle_hash(fields["file_bundle"])


def test_build_apply_envelope_fields_durable_transition(temp_git_repo: Path) -> None:
    bundle = _sample_bundle(revision=5)
    fields = build_apply_envelope_fields(
        bundle,
        "propose_gate",
        ApplyMode.DURABLE_TRANSITION,
        repo_root=temp_git_repo,
    )

    assert fields["suggested_commit_message"] == "circleai: propose_gate [5]"
    assert "git add .circleai && git commit" in fields["commit_reminder"]
    assert fields["suggested_commit_message"] in fields["commit_reminder"]
    assert fields["bundle_hash"] == compute_bundle_hash(fields["file_bundle"])


def test_bundle_hash_stable_under_entry_order(temp_git_repo: Path) -> None:
    entries = render_file_bundle(_sample_bundle(), temp_git_repo)
    shuffled = list(reversed(entries))
    assert compute_bundle_hash(entries) == compute_bundle_hash(shuffled)
