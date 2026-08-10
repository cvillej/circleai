"""Tests for per-tool request_id context (L06)."""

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
from circleai.logging.context import (
    bind_request_id,
    clear_request_context,
    request_context,
    set_request_id_span_attribute,
)
from circleai.logging.otel import shutdown_otel
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import with_request_context


def _reset_tracer_provider() -> None:
    """Clear the global OTel TracerProvider (test isolation only)."""
    trace._TRACER_PROVIDER = None
    trace._TRACER_PROVIDER_SET_ONCE._done = False


@pytest.fixture(autouse=True)
def reset_logging_and_context_state() -> None:
    """Isolate tests from global logging, OTel, and structlog contextvars."""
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


def _read_jsonl(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_request_context_generates_unique_ids() -> None:
    with request_context() as first_id:
        assert first_id
        with request_context() as nested_id:
            assert nested_id
            assert nested_id != first_id
    with request_context() as second_id:
        assert second_id
        assert second_id != first_id


def test_request_context_clears_after_exit(tmp_path: Path) -> None:
    configure_logging(_settings(log_dir=tmp_path))

    with request_context() as bound_id:
        get_logger("circleai.test").info("inside_context", marker="inside")

    get_logger("circleai.test").info("outside_context", marker="outside")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 2
    inside = next(record for record in records if record["marker"] == "inside")
    outside = next(record for record in records if record["marker"] == "outside")
    assert inside["request_id"] == bound_id
    assert "request_id" not in outside


def test_log_includes_request_id_during_active_span(tmp_path: Path) -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    configure_logging(_settings(log_dir=tmp_path))
    tracer = trace.get_tracer("circleai.test")

    with tracer.start_as_current_span("tools/call orient"):
        with request_context() as bound_id:
            get_logger("circleai.test").warning("domain_rejection", tool="orient")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    assert records[0]["request_id"] == bound_id

    exported = exporter.get_finished_spans()
    assert len(exported) == 1
    assert exported[0].attributes["circleai.request_id"] == bound_id


def test_set_request_id_span_attribute_on_active_span() -> None:
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    tracer = trace.get_tracer("circleai.test")
    with tracer.start_as_current_span("tools/call start_slice"):
        request_id = bind_request_id()
        set_request_id_span_attribute(request_id)

    exported = exporter.get_finished_spans()
    assert len(exported) == 1
    assert exported[0].attributes["circleai.request_id"] == request_id
    clear_request_context()


def test_with_request_context_clears_on_exception() -> None:
    def _boom(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        raise RuntimeError("boom")

    wrapped = with_request_context(_boom)

    with pytest.raises(RuntimeError, match="boom"):
        wrapped(TransitionContext.from_repo(Path(".")))

    structlog.contextvars.bind_contextvars(probe="after")
    context = structlog.contextvars.get_contextvars()
    assert "request_id" not in context
    assert context["probe"] == "after"
    structlog.contextvars.clear_contextvars()
