"""Tests for host enforcement — trailer and hygiene policy (C13)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from circleai.betting import PitchFields, pitch_mark_shaped, pitch_upsert
from circleai.consent import propose_gate, resolve_gate
from circleai.dispatch import arm_dispatch
from circleai.execution import SliceDef, backlog_upsert, start_slice, suggested_trailer
from circleai.git_sor import GitSorAdapter
from circleai.host_enforcement.entry import main, run_validation
from circleai.host_enforcement.policy import validate_commit_policy
from circleai.models import Actor, ApprovalKind, BetResolution, DispatchState
from circleai.plan_integrity import PlanIntegrity


def _commit_readme(repo: Path) -> None:
    readme = repo / "README.md"
    readme.write_text("# test\n", encoding="utf-8")
    subprocess.run(["git", "add", "README.md"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)


def _integrity(repo: Path) -> PlanIntegrity:
    return PlanIntegrity(GitSorAdapter(repo_root=repo))


def _seed_sor(repo: Path) -> PlanIntegrity:
    _commit_readme(repo)
    integrity = _integrity(repo)
    result = integrity.run_durable_mutator(
        action="seed",
        expected_revision=0,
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
    bundle = integrity._load_bundle()
    assert bundle.plan.dispatch.state == DispatchState.AWAIT_DISPATCH
    return bundle.manifest.revision


def _seed_backlog(integrity: PlanIntegrity, slice_ids: list[str] | None = None) -> None:
    ids = slice_ids or ["s1"]
    backlog_upsert(
        integrity,
        slices={sid: SliceDef(title=f"Slice {sid}") for sid in ids},
        backlog_order=ids,
    )


def _arm(integrity: PlanIntegrity, revision: int, slice_id: str | None = None) -> int:
    result = arm_dispatch(
        integrity,
        actor=Actor.HUMAN,
        expected_revision=revision,
        slice_id=slice_id,
    )
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def _start(integrity: PlanIntegrity, revision: int, slice_id: str = "s1") -> int:
    result = start_slice(
        integrity,
        slice_id=slice_id,
        session_id="agent-1",
        expected_revision=revision,
        actor=Actor.AGENT,
    )
    assert result.ok is True
    return integrity._load_bundle().manifest.revision


def _seed_claimed_slice(repo: Path) -> PlanIntegrity:
    integrity = _seed_sor(repo)
    _seed_active_pitch(integrity)
    _seed_backlog(integrity)
    revision = _arm(integrity, integrity._load_bundle().manifest.revision)
    _start(integrity, revision)
    claim = integrity._load_bundle().plan.session_claim
    assert claim is not None
    assert claim.slice_id == "s1"
    return integrity


def test_wrong_trailer_vs_claimed_slice_rejects(temp_git_repo: Path) -> None:
    integrity = _seed_claimed_slice(temp_git_repo)
    plan = integrity._load_bundle().plan
    result = validate_commit_policy(
        message=f"bad\n\n{suggested_trailer('s2')}",
        changed_files=["src/main.py"],
        plan=plan,
    )
    assert result.ok is False
    assert result.code == "wrong_trailer"


def test_matching_trailer_while_claimed_allows(temp_git_repo: Path) -> None:
    integrity = _seed_claimed_slice(temp_git_repo)
    plan = integrity._load_bundle().plan
    result = validate_commit_policy(
        message=f"implement\n\n{suggested_trailer('s1')}",
        changed_files=["src/main.py"],
        plan=plan,
    )
    assert result.ok is True


def test_no_trailer_while_claimed_allows_intermediate(temp_git_repo: Path) -> None:
    integrity = _seed_claimed_slice(temp_git_repo)
    plan = integrity._load_bundle().plan
    result = validate_commit_policy(
        message="wip checkpoint",
        changed_files=["src/main.py"],
        plan=plan,
    )
    assert result.ok is True


def test_trailer_without_claim_rejects(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    result = validate_commit_policy(
        message=f"orphan\n\n{suggested_trailer('s1')}",
        changed_files=["src/main.py"],
        plan=None,
    )
    assert result.ok is False
    assert result.code == "trailer_without_claim"


def test_pure_circleai_sor_commit_allows(temp_git_repo: Path) -> None:
    _seed_sor(temp_git_repo)
    result = validate_commit_policy(
        message="circleai: seed [1]",
        changed_files=[".circleai/plan.json", ".circleai/manifest.json"],
        plan=None,
    )
    assert result.ok is True


def test_no_active_bet_docs_hygiene_allows(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    result = validate_commit_policy(
        message="docs update",
        changed_files=["docs/guide.md"],
        plan=None,
    )
    assert result.ok is True


def test_no_active_bet_root_readme_allows(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    result = validate_commit_policy(
        message="readme tweak",
        changed_files=["README.md"],
        plan=None,
    )
    assert result.ok is True


def test_no_active_bet_src_rejects(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    result = validate_commit_policy(
        message="feature work",
        changed_files=["src/foo.py"],
        plan=None,
    )
    assert result.ok is False
    assert result.code == "non_hygiene_no_bet"


def test_active_bet_non_hygiene_without_trailer_allows(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    _seed_active_pitch(integrity)
    plan = integrity._load_bundle().plan
    result = validate_commit_policy(
        message="implement feature",
        changed_files=["src/foo.py"],
        plan=plan,
    )
    assert result.ok is True


def test_run_validation_rejects_non_hygiene_when_no_bet(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    result = run_validation(
        repo_root=temp_git_repo,
        message="feature work",
        changed_files=["src/foo.py"],
    )
    assert result.ok is False
    assert result.code == "non_hygiene_no_bet"


def test_entry_ci_mode_matches_library(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    (temp_git_repo / "src").mkdir()
    (temp_git_repo / "src" / "foo.py").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/foo.py"], cwd=temp_git_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "feature work"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=temp_git_repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    library = run_validation(
        repo_root=temp_git_repo,
        message="feature work",
        changed_files=["src/foo.py"],
    )
    assert library.ok is False

    exit_code = main(["--commit", sha, "--repo", str(temp_git_repo)])
    assert exit_code == 1


def test_entry_allows_hygiene_commit_ci_mode(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    docs = temp_git_repo / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text("# guide\n", encoding="utf-8")
    subprocess.run(["git", "add", "docs/guide.md"], cwd=temp_git_repo, check=True, capture_output=True)
    subprocess.run(
        ["git", "commit", "-m", "docs update"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
    )
    sha = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=temp_git_repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()

    exit_code = main(["--commit", sha, "--repo", str(temp_git_repo)])
    assert exit_code == 0


def test_commit_msg_hook_mode_rejects_staged_non_hygiene(temp_git_repo: Path) -> None:
    _commit_readme(temp_git_repo)
    src = temp_git_repo / "src"
    src.mkdir()
    (src / "foo.py").write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "add", "src/foo.py"], cwd=temp_git_repo, check=True, capture_output=True)

    msg_file = temp_git_repo / "COMMIT_MSG"
    msg_file.write_text("feature work\n", encoding="utf-8")
    exit_code = main([str(msg_file), "--repo", str(temp_git_repo)])
    assert exit_code == 1
