"""Tests for ProcessMemory append-only decision log (C04)."""

from __future__ import annotations

import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest

from circleai.git_sor import GitSorAdapter
from circleai.git_sor.paths import decisions_dir
from circleai.models import Actor, DecisionEventType, DirtyReason, DirtyState
from circleai.plan_integrity import PlanIntegrity
from circleai.process_memory import (
    DecisionLogError,
    RECORD_BY_EVENT_TYPE,
    append,
    record_arm_dispatch,
    record_escape_hatch_repair,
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


def test_append_via_mutator_is_durable_after_sor_commit(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    at = datetime(2026, 8, 10, 12, 0, 0, tzinfo=UTC)

    result = integrity.run_durable_mutator(
        action="arm_dispatch",
        expected_revision=1,
        mutate=lambda bundle: record_arm_dispatch(
            bundle,
            body="Armed slice s1 for session",
            payload={"slice_id": "s1"},
            entry_id="dec-arm-1",
            at=at,
        ),
    )

    assert result.ok is True
    assert result.revision == 2

    adapter = GitSorAdapter(repo_root=temp_git_repo)
    reloaded = adapter.load()
    assert "dec-arm-1" in reloaded.decisions
    entry = reloaded.decisions["dec-arm-1"]
    assert entry.event_type == DecisionEventType.ARM_DISPATCH.value
    assert entry.body == "Armed slice s1 for session"
    assert entry.payload == {"slice_id": "s1"}
    assert entry.at == at

    decision_files = list(decisions_dir(temp_git_repo).glob("*.md"))
    assert len(decision_files) == 1
    assert decision_files[0].name == "20260810T120000Z-dec-arm-1.md"


def test_append_rejects_duplicate_entry_id(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    bundle = integrity._load_bundle()

    record_arm_dispatch(bundle, entry_id="dup-id", body="first")

    with pytest.raises(DecisionLogError, match="already exists"):
        append(
            bundle,
            event_type=DecisionEventType.RESOLVE_GATE,
            entry_id="dup-id",
            body="second",
        )


def test_prior_entry_unchanged_after_later_append(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    at_first = datetime(2026, 8, 10, 10, 0, 0, tzinfo=UTC)
    at_second = datetime(2026, 8, 10, 11, 0, 0, tzinfo=UTC)

    integrity.run_durable_mutator(
        action="arm_dispatch",
        expected_revision=1,
        mutate=lambda bundle: record_arm_dispatch(
            bundle,
            entry_id="first",
            body="first rationale",
            at=at_first,
        ),
    )

    integrity.run_durable_mutator(
        action="resolve_gate",
        expected_revision=2,
        mutate=lambda bundle: append(
            bundle,
            event_type=DecisionEventType.RESOLVE_GATE,
            entry_id="second",
            body="second rationale",
            at=at_second,
        ),
    )

    reloaded = GitSorAdapter(repo_root=temp_git_repo).load()
    first = reloaded.decisions["first"]
    assert first.body == "first rationale"
    assert first.event_type == DecisionEventType.ARM_DISPATCH.value
    assert first.at == at_first


@pytest.mark.parametrize("event_type", list(DecisionEventType))
def test_catalog_callables_produce_event_type(
    temp_git_repo: Path,
    event_type: DecisionEventType,
) -> None:
    integrity = _seed_sor(temp_git_repo)
    record_fn = RECORD_BY_EVENT_TYPE[event_type]
    entry_id = f"evt-{event_type.value}"

    integrity.run_durable_mutator(
        action=f"record_{event_type.value}",
        expected_revision=1,
        mutate=lambda bundle: record_fn(
            bundle,
            entry_id=entry_id,
            body=f"recorded {event_type.value}",
        ),
    )

    reloaded = GitSorAdapter(repo_root=temp_git_repo).load()
    assert reloaded.decisions[entry_id].event_type == event_type.value


def test_append_rejects_unknown_event_type(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)
    bundle = integrity._load_bundle()

    with pytest.raises(DecisionLogError, match="unknown decision event type"):
        append(bundle, event_type="not_a_real_event")


def test_fix_tree_appends_escape_hatch_repair_in_same_sor_commit(
    temp_git_repo: Path,
) -> None:
    integrity = _seed_sor(temp_git_repo)
    bundle = integrity._load_bundle()
    bundle.plan.dirty = DirtyState.CONFLICT
    bundle.plan.dirty_reason = DirtyReason.MERGE_CONFLICT
    integrity._adapter.write_working_tree(bundle)

    result = integrity.fix_tree(actor=Actor.HUMAN)

    assert result.ok is True
    assert result.revision == 2

    reloaded = GitSorAdapter(repo_root=temp_git_repo).load()
    assert len(reloaded.decisions) == 1
    entry = next(iter(reloaded.decisions.values()))
    assert entry.event_type == DecisionEventType.ESCAPE_HATCH_REPAIR.value
    assert entry.payload == {"actor": "human"}

    log = subprocess.run(
        ["git", "log", "--oneline"],
        cwd=temp_git_repo,
        check=True,
        capture_output=True,
        text=True,
    )
    assert "circleai: fix_tree [2]" in log.stdout
    assert list(decisions_dir(temp_git_repo).glob("*.md"))


def test_decision_log_does_not_write_adrs(temp_git_repo: Path) -> None:
    integrity = _seed_sor(temp_git_repo)

    integrity.run_durable_mutator(
        action="arm_dispatch",
        expected_revision=1,
        mutate=lambda bundle: record_arm_dispatch(bundle, entry_id="dec-only"),
    )

    adrs_path = temp_git_repo / ".circleai" / "adrs"
    assert not adrs_path.exists() or list(adrs_path.glob("*.md")) == []
