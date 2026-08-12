"""Tests for domain child spans (L10 / T-SPAN-01)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
import structlog
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import text

from circleai.config import CircleAISettings
from circleai.git_sor import GitSorAdapter
from circleai.git_sor.bundle import RepoPlanBundle
from circleai.issues.db import uow_scope
from circleai.logging.configure import configure_logging
from circleai.logging.otel import shutdown_otel, start_span
from circleai.models.enums import RejectionCode
from circleai.workspace.verify import verify_pending_apply
from sync_test_helpers import seed_sor


def _reset_tracer_provider() -> None:
    trace._TRACER_PROVIDER = None
    trace._TRACER_PROVIDER_SET_ONCE._done = False


@pytest.fixture(autouse=True)
def reset_logging_and_otel_state() -> None:
    shutdown_otel()
    _reset_tracer_provider()
    structlog.contextvars.clear_contextvars()
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(logging.WARNING)
    structlog.reset_defaults()
    yield
    shutdown_otel()
    _reset_tracer_provider()
    structlog.contextvars.clear_contextvars()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    structlog.reset_defaults()


def _settings(*, log_dir: Path, log_level: str = "INFO") -> CircleAISettings:
    return CircleAISettings(
        log_level=log_level,
        log_dir=log_dir,
        log_to_stderr=False,
        otel_enabled=False,
    )


def _setup_in_memory_tracer() -> InMemorySpanExporter:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    return exporter


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _span_by_name(exporter: InMemorySpanExporter, name: str):
    for span in exporter.get_finished_spans():
        if span.name == name:
            return span
    msg = f"span {name!r} not found in {[s.name for s in exporter.get_finished_spans()]}"
    raise AssertionError(msg)


def _assert_child_of(exporter: InMemorySpanExporter, child_name: str, parent_name: str) -> None:
    child = _span_by_name(exporter, child_name)
    parent = _span_by_name(exporter, parent_name)
    assert child.parent is not None
    assert child.parent.span_id == parent.context.span_id


def test_t_span_01_git_load_nests_under_parent(temp_git_repo: Path) -> None:
    """T-SPAN-01: GitSorAdapter.load emits circleai.git.load under the active span."""
    exporter = _setup_in_memory_tracer()
    tracer = trace.get_tracer("circleai.test")

    with tracer.start_as_current_span("tools/call orient"):
        GitSorAdapter(repo_root=temp_git_repo).load()

    _assert_child_of(exporter, "circleai.git.load", "tools/call orient")


def test_t_span_01_verify_nests_under_parent(
    temp_git_repo: Path,
    workspace_store,
) -> None:
    """T-SPAN-01: verify_pending_apply emits circleai.git.verify under the active span."""
    exporter = _setup_in_memory_tracer()
    tracer = trace.get_tracer("circleai.test")

    with tracer.start_as_current_span("tools/call orient"):
        outcome = verify_pending_apply(temp_git_repo, workspace_store)

    assert outcome.status.value == "noop"
    _assert_child_of(exporter, "circleai.git.verify", "tools/call orient")


def test_t_span_01_uow_scope_nests_under_parent(database_url: str) -> None:
    """T-SPAN-01: uow_scope emits circleai.db.uow under the active span."""
    exporter = _setup_in_memory_tracer()
    tracer = trace.get_tracer("circleai.test")

    with tracer.start_as_current_span("tools/call issue_list"):
        with uow_scope(database_url) as session:
            session.execute(text("SELECT 1"))

    _assert_child_of(exporter, "circleai.db.uow", "tools/call issue_list")


def test_t_span_01_mutate_nests_under_parent(
    temp_git_repo: Path,
    workspace_store,
    tmp_path: Path,
) -> None:
    """T-SPAN-01: run_durable_mutator emits circleai.plan.mutate under the active span."""
    exporter = _setup_in_memory_tracer()
    configure_logging(_settings(log_dir=tmp_path))
    integrity = seed_sor(temp_git_repo, workspace_store)
    exporter.clear()
    tracer = trace.get_tracer("circleai.test")

    with tracer.start_as_current_span("tools/call complete_slice"):
        result = integrity.run_durable_mutator(
            action="noop",
            expected_revision=1,
            mutate=lambda _bundle: None,
        )

    assert result.ok is True
    _assert_child_of(exporter, "circleai.plan.mutate", "tools/call complete_slice")


def test_t_span_01_mutate_failure_log_carries_trace_id(
    temp_git_repo: Path,
    workspace_store,
    tmp_path: Path,
) -> None:
    """T-SPAN-01: failure logs emitted during a parent span include trace_id."""
    exporter = _setup_in_memory_tracer()
    configure_logging(_settings(log_dir=tmp_path))
    integrity = seed_sor(temp_git_repo, workspace_store)
    exporter.clear()
    tracer = trace.get_tracer("circleai.test")

    def _fail(_bundle: RepoPlanBundle) -> None:
        raise ValueError("mutator blew up")

    with tracer.start_as_current_span("tools/call complete_slice") as parent_span:
        result = integrity.run_durable_mutator(
            action="fail",
            expected_revision=1,
            mutate=_fail,
        )
        parent_trace_id = format(parent_span.get_span_context().trace_id, "032x")

    assert result.ok is False
    assert result.code == RejectionCode.GUARD_FAILED
    _assert_child_of(exporter, "circleai.plan.mutate", "tools/call complete_slice")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["event"] == "mutator_callback_failed"
    assert record["trace_id"] == parent_trace_id


def test_start_span_helper_nests_under_parent() -> None:
    """start_span creates a named child under the current trace context."""
    exporter = _setup_in_memory_tracer()
    tracer = trace.get_tracer("circleai.test")

    with tracer.start_as_current_span("parent.tool"):
        with start_span("circleai.git.load"):
            pass

    _assert_child_of(exporter, "circleai.git.load", "parent.tool")
