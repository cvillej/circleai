"""Tests for Knowledge ADR registry and planning-consult reads (C09)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import propose_gate, resolve_gate
from circleai.dispatch import arm_dispatch
from circleai.execution import (
    SliceDef,
    backlog_upsert,
    complete_slice,
    start_slice,
    suggested_trailer,
)
from circleai.git_sor import GitSorAdapter
from circleai.git_sor.paths import adr_path
from circleai.knowledge import (
    adr_get,
    adr_list,
    pack_accepted_adrs,
)
from circleai.models import (
    Actor,
    ApprovalDraft,
    ApprovalKind,
    ApprovalStatus,
    BetResolution,
    GateResolution,
)
from circleai.models.enums import AdrStatus, DispatchState
from circleai.models.serde import load_adr_document
from circleai.plan_integrity import PlanIntegrity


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


def _integrity(repo: Path) -> PlanIntegrity:
    return PlanIntegrity(GitSorAdapter(repo_root=repo))


def _seed_sor(repo: Path, *, revision: int = 0) -> PlanIntegrity:
    _commit_readme(repo)
    integrity = _integrity(repo)
    result = integrity.run_durable_mutator(
        action="seed",
        expected_revision=revision,
        mutate=lambda bundle: None,
    )
    assert result.ok is True
    return integrity


def _full_pitch_fields() -> PitchFields:
    return PitchFields(
        problem="Users cannot log in",
        approach="Add OAuth",
        rabbit_holes="Third-party rate limits",
        no_gos="No social login",
        done_when="Login works in staging",
    )


def _seed_shaped_pitch(integrity: PlanIntegrity, pitch_id: str = "p1") -> int:
    pitch_upsert(
        integrity,
        pitch_id=pitch_id,
        queue_position=0,
        fields=_full_pitch_fields(),
    )
    result = pitch_mark_shaped(integrity, pitch_id=pitch_id, expected_revision=1)
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def _seed_active_pitch(integrity: PlanIntegrity, pitch_id: str = "p1") -> int:
    revision = _seed_shaped_pitch(integrity, pitch_id)
    propose_gate(
        integrity,
        kind=ApprovalKind.BET,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="bet-1",
        target_pitch_id=pitch_id,
    )
    revision = integrity._load_bundle().manifest.revision
    resolve_gate(
        integrity,
        approval_id="bet-1",
        resolution=BetResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )
    return integrity._load_bundle().manifest.revision


def _propose_adr_create(
    integrity: PlanIntegrity,
    *,
    approval_id: str,
    title: str,
    revision: int | None = None,
    **draft_fields: str,
) -> int:
    if revision is None:
        revision = integrity._load_bundle().manifest.revision
    draft = ApprovalDraft(title=title, **draft_fields)
    result = propose_gate(
        integrity,
        kind=ApprovalKind.ADR_CREATE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id=approval_id,
        draft=draft,
    )
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def _approve_adr(integrity: PlanIntegrity, approval_id: str, revision: int) -> None:
    result = resolve_gate(
        integrity,
        approval_id=approval_id,
        resolution=GateResolution.APPROVE,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )
    assert result.ok is True


def test_adr_create_reject_leaves_no_registry_entry(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _propose_adr_create(integrity, approval_id="adr-1", title="Rejected ADR")

    result = resolve_gate(
        integrity,
        approval_id="adr-1",
        resolution=GateResolution.REJECT,
        expected_revision=revision,
        actor=Actor.HUMAN,
    )

    assert result.ok is True
    bundle = integrity._load_bundle()
    assert not bundle.adrs
    assert bundle.plan.adrs_index == []
    assert not adr_path(temp_git_repo, "adr-1").exists()
    assert bundle.approvals["adr-1"].status == ApprovalStatus.REJECTED


def test_adr_create_approve_writes_file_and_registry(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _propose_adr_create(
        integrity,
        approval_id="adr-1",
        title="Use Postgres for issues",
        context="Need supporting store",
        decision="Adopt Postgres",
        consequences="Ops overhead",
    )
    _approve_adr(integrity, "adr-1", revision)

    path = adr_path(temp_git_repo, "adr-1")
    assert path.exists()
    doc = load_adr_document(path.read_text(encoding="utf-8"))
    assert doc.id == "adr-1"
    assert doc.status == AdrStatus.ACCEPTED
    assert doc.title == "Use Postgres for issues"
    assert doc.context == "Need supporting store"

    reloaded = GitSorAdapter(repo_root=temp_git_repo).load()
    assert reloaded.adrs["adr-1"].status == AdrStatus.ACCEPTED
    assert "adr-1" in reloaded.plan.adrs_index


def test_adr_deprecate_approve(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _propose_adr_create(integrity, approval_id="adr-1", title="Old decision")
    _approve_adr(integrity, "adr-1", revision)

    revision = integrity._load_bundle().manifest.revision
    result = propose_gate(
        integrity,
        kind=ApprovalKind.ADR_DEPRECATE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="dep-1",
        target_adr_id="adr-1",
    )
    assert result.ok is True
    revision = integrity._load_bundle().manifest.revision
    _approve_adr(integrity, "dep-1", revision)

    doc = integrity._load_bundle().adrs["adr-1"]
    assert doc.status == AdrStatus.DEPRECATED


def test_adr_supersede_links_and_pack_prefers_accepted(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _propose_adr_create(integrity, approval_id="adr-1", title="Original")
    _approve_adr(integrity, "adr-1", revision)

    revision = integrity._load_bundle().manifest.revision
    result = propose_gate(
        integrity,
        kind=ApprovalKind.ADR_SUPERSEDE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="adr-2",
        target_adr_id="adr-1",
        draft=ApprovalDraft(
            title="Replacement",
            context="Changed context",
            decision="New decision",
            consequences="New consequences",
        ),
    )
    assert result.ok is True
    revision = integrity._load_bundle().manifest.revision
    _approve_adr(integrity, "adr-2", revision)

    bundle = integrity._load_bundle()
    assert bundle.adrs["adr-1"].status == AdrStatus.SUPERSEDED
    replacement = bundle.adrs["adr-2"]
    assert replacement.status == AdrStatus.ACCEPTED
    assert replacement.supersedes == "adr-1"

    accepted = pack_accepted_adrs(bundle)
    assert [item.id for item in accepted] == ["adr-2"]


def test_adr_list_and_get_are_non_mutating(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _propose_adr_create(integrity, approval_id="adr-1", title="Listed ADR")
    _approve_adr(integrity, "adr-1", revision)

    before_revision = integrity._load_bundle().manifest.revision
    listed = adr_list(integrity)
    fetched = adr_get(integrity, "adr-1")
    missing = adr_get(integrity, "missing")

    assert before_revision == integrity._load_bundle().manifest.revision
    assert len(listed) == 1
    assert listed[0].id == "adr-1"
    assert listed[0].status == AdrStatus.ACCEPTED
    assert fetched is not None
    assert fetched.title == "Listed ADR"
    assert missing is None

    deprecated_only = adr_list(integrity, status=AdrStatus.DEPRECATED)
    assert deprecated_only == []


def test_supersede_propose_rejects_unknown_target(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = integrity._load_bundle().manifest.revision

    result = propose_gate(
        integrity,
        kind=ApprovalKind.ADR_SUPERSEDE,
        expected_revision=revision,
        actor=Actor.AGENT,
        approval_id="adr-2",
        target_adr_id="missing",
        draft=ApprovalDraft(title="Replacement"),
    )

    assert result.ok is False


def test_complete_slice_does_not_touch_adr_registry(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    revision = _seed_active_pitch(integrity)
    backlog_upsert(
        integrity,
        slices={"s1": SliceDef(title="Slice s1")},
        backlog_order=["s1"],
    )
    revision = integrity._load_bundle().manifest.revision
    result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
    )
    assert result.ok is True
    revision = integrity._load_bundle().manifest.revision
    result = start_slice(
        integrity,
        slice_id="s1",
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert result.ok is True

    src = temp_git_repo / "src"
    src.mkdir(exist_ok=True)
    (src / "main.py").write_text("print('ok')\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/main.py"], cwd=temp_git_repo, check=True)
    subprocess.run(
        ["git", "commit", "-m", f"implement\n\n{suggested_trailer('s1')}"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )

    revision = integrity._load_bundle().manifest.revision
    with patch("circleai.knowledge.service.apply_adr_resolve") as mock_apply:
        result = complete_slice(
            integrity,
            slice_id="s1",
            session_id="agent-1",
            expected_revision=revision,
            actor=Actor.AGENT,
        )
        mock_apply.assert_not_called()

    assert result.ok is True
    assert not integrity._load_bundle().adrs
    assert integrity._load_bundle().plan.dispatch.state == DispatchState.EMPTY_BACKLOG_READY_TO_SHIP
