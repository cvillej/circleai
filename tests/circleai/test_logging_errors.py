"""Tests for L09 error-handling pass (T-ERR-01)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import structlog

from circleai.config import CircleAISettings
from circleai.git_sor import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.logging.configure import configure_logging
from circleai.logging.otel import shutdown_otel
from circleai.models.enums import DirtyReason, RejectionCode
from circleai.orientation.service import _maybe_sync_last_sor_sha
from circleai.plan_integrity import PlanIntegrity
from sync_test_helpers import integrity_with_store, seed_sor


def _reset_logging_state() -> None:
    shutdown_otel()
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(logging.WARNING)
    structlog.reset_defaults()
    structlog.contextvars.clear_contextvars()


@pytest.fixture(autouse=True)
def reset_logging_state() -> None:
    _reset_logging_state()
    yield
    _reset_logging_state()


def _settings(*, log_dir: Path, log_level: str = "INFO") -> CircleAISettings:
    return CircleAISettings(
        log_level=log_level,
        log_dir=log_dir,
        log_to_stderr=False,
        otel_enabled=False,
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_t_err_01_load_bundle_failure_emits_error_and_returns_empty(
    temp_git_repo: Path,
    workspace_store,
    tmp_path: Path,
) -> None:
    """T-ERR-01: former silent _load_bundle catch emits error and keeps empty fallback."""
    configure_logging(_settings(log_dir=tmp_path))
    integrity = integrity_with_store(temp_git_repo, workspace_store)
    workspace_store.get_or_create_workspace(temp_git_repo)

    with patch.object(
        workspace_store,
        "load_working_bundle",
        side_effect=RuntimeError("pg unavailable"),
    ):
        bundle = integrity._load_bundle()

    assert bundle.manifest.revision == 0
    assert bundle.plan.pitches == {}

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["level"] == "error"
    assert record["event"] == "working_bundle_load_failed"
    assert record["reason"] == "no_circleai_dir"
    assert "RuntimeError" in record["exception"]


def test_t_err_01_mutator_failure_emits_error_and_rejection_envelope(
    temp_git_repo: Path,
    workspace_store,
    tmp_path: Path,
) -> None:
    """T-ERR-01: mutator callback failure emits error log and returns RejectionEnvelope."""
    configure_logging(_settings(log_dir=tmp_path))
    integrity = seed_sor(temp_git_repo, workspace_store)

    def _fail(_bundle: RepoPlanBundle) -> None:
        raise ValueError("mutator blew up")

    result = integrity.run_durable_mutator(
        action="fail",
        expected_revision=1,
        mutate=_fail,
    )

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    assert result.dirty_reason == DirtyReason.TRANSITION_FAILED
    assert "mutator blew up" in result.message

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["level"] == "error"
    assert record["event"] == "mutator_callback_failed"
    assert record["action"] == "fail"
    assert record["from_revision"] == 1
    assert "ValueError" in record["exception"]


def test_last_sor_sha_sync_skipped_emits_warning(
    temp_git_repo: Path,
    workspace_store,
    tmp_path: Path,
) -> None:
    configure_logging(_settings(log_dir=tmp_path))
    integrity = seed_sor(temp_git_repo, workspace_store)
    bundle = integrity._load_bundle()
    adapter = GitSorAdapter(repo_root=temp_git_repo)

    with patch(
        "circleai.orientation.service.get_commit_files",
        side_effect=RuntimeError("git show failed"),
    ), patch(
        "circleai.orientation.service._head_sha",
        return_value="abc123",
    ):
        _maybe_sync_last_sor_sha(adapter, bundle, workspace_store)

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["level"] == "warning"
    assert record["event"] == "last_sor_sha_sync_skipped"
    assert record["reason"] == "get_commit_files_failed"


def test_conflict_bundle_load_fallback_emits_warning(
    temp_git_repo: Path,
    workspace_store,
    tmp_path: Path,
) -> None:
    configure_logging(_settings(log_dir=tmp_path))
    integrity = integrity_with_store(temp_git_repo, workspace_store)

    bundle = integrity._load_bundle_despite_conflict()

    assert bundle.manifest.revision == 0
    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["level"] == "warning"
    assert record["event"] == "conflict_bundle_load_fallback_empty"
