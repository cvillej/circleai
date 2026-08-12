"""Tests for handler instrumentation (L07/L12, T-AUDIT-01..03, T-CORR-01)."""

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

from circleai.config import CircleAISettings
from circleai.logging.configure import configure_logging, get_logger
from circleai.logging.instrument import with_instrumentation
from circleai.logging.otel import shutdown_otel
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import with_request_context


def _reset_tracer_provider() -> None:
    trace._TRACER_PROVIDER = None
    trace._TRACER_PROVIDER_SET_ONCE._done = False


@pytest.fixture(autouse=True)
def reset_logging_and_context_state() -> None:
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


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _register_like_handler(name: str, handler):
    return with_request_context(with_instrumentation(name, handler))


def test_t_audit_01_success_sets_ok_attr_without_info_spam(tmp_path: Path) -> None:
    """T-AUDIT-01: success path sets circleai.ok=true; no INFO start/end spam."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    configure_logging(_settings(log_dir=tmp_path, log_level="INFO"))
    tracer = trace.get_tracer("circleai.test")

    def _success(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True, "revision": 1, "dirty": False}

    wrapped = _register_like_handler("orient", _success)
    ctx = TransitionContext.from_repo(Path("."))

    with tracer.start_as_current_span("tools/call orient"):
        result = wrapped(ctx, actor="human", expected_revision=1)

    assert result["ok"] is True
    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert records == []

    exported = exporter.get_finished_spans()
    assert len(exported) == 1
    attrs = exported[0].attributes
    assert attrs["circleai.ok"] is True
    assert attrs["circleai.tool"] == "orient"
    assert attrs["circleai.actor"] == "human"
    assert attrs["circleai.expected_revision"] == 1


def test_t_audit_02_rejection_emits_warning_and_span_attrs(tmp_path: Path) -> None:
    """T-AUDIT-02: rejection produces warning log + circleai.code span attr."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    configure_logging(_settings(log_dir=tmp_path, log_level="INFO"))
    tracer = trace.get_tracer("circleai.test")

    def _reject(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": False,
            "code": "illegal_actor",
            "message": "arm_dispatch requires human actor",
        }

    wrapped = _register_like_handler("arm_dispatch", _reject)
    ctx = TransitionContext.from_repo(Path("."))

    with tracer.start_as_current_span("tools/call arm_dispatch"):
        result = wrapped(ctx, actor="agent", session_id="sess-1")

    assert result["ok"] is False
    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["level"] == "warning"
    assert record["event"] == "tool_rejected"
    assert record["tool"] == "arm_dispatch"
    assert record["code"] == "illegal_actor"
    assert "human" in record["message"]
    assert "request_id" in record

    exported = exporter.get_finished_spans()
    assert len(exported) == 1
    attrs = exported[0].attributes
    assert attrs["circleai.ok"] is False
    assert attrs["circleai.code"] == "illegal_actor"
    assert attrs["circleai.actor"] == "agent"
    assert attrs["circleai.session_id"] == "sess-1"


def test_t_corr_01_rejection_includes_request_and_trace_ids(tmp_path: Path) -> None:
    """T-CORR-01: instrumented rejection log carries request_id and trace correlation."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    configure_logging(_settings(log_dir=tmp_path, log_level="INFO"))
    tracer = trace.get_tracer("circleai.test")

    def _reject(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        return {
            "ok": False,
            "code": "illegal_actor",
            "message": "orient requires agent actor",
        }

    wrapped = _register_like_handler("orient", _reject)
    ctx = TransitionContext.from_repo(Path("."))

    with tracer.start_as_current_span("tools/call orient") as span:
        span_context = span.get_span_context()
        expected_trace_id = format(span_context.trace_id, "032x")
        expected_span_id = format(span_context.span_id, "016x")
        result = wrapped(ctx, actor="human", session_id="sess-corr")

    assert result["ok"] is False
    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["event"] == "tool_rejected"
    assert record["request_id"]
    assert record["trace_id"] == expected_trace_id
    assert record["span_id"] == expected_span_id

    exported = exporter.get_finished_spans()
    assert len(exported) == 1
    assert exported[0].attributes["circleai.request_id"] == record["request_id"]


def test_t_audit_03_exception_emits_error_and_reraises(tmp_path: Path) -> None:
    """T-AUDIT-03: unexpected exception emits error log with traceback and re-raises."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    configure_logging(_settings(log_dir=tmp_path, log_level="INFO"))
    tracer = trace.get_tracer("circleai.test")

    def _boom(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("boom")

    wrapped = _register_like_handler("complete_slice", _boom)
    ctx = TransitionContext.from_repo(Path("."))

    with tracer.start_as_current_span("tools/call complete_slice"):
        with pytest.raises(RuntimeError, match="boom"):
            wrapped(ctx)

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["level"] == "error"
    assert record["event"] == "tool_exception"
    assert record["tool"] == "complete_slice"
    assert "RuntimeError" in record["exception"]

    exported = exporter.get_finished_spans()
    assert len(exported) == 1
    assert exported[0].status.status_code.name == "ERROR"


def test_instrumentation_clears_tool_contextvar_after_call() -> None:
    def _success(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}

    wrapped = with_instrumentation("orient", _success)
    ctx = TransitionContext.from_repo(Path("."))
    wrapped(ctx)

    context = structlog.contextvars.get_contextvars()
    assert "tool" not in context
