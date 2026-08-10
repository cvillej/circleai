"""Tests for OpenTelemetry bootstrap and log correlation (L05 / T-OTEL-02, T-CORR-01)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
import structlog
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from circleai.config import CircleAISettings
from circleai.logging.configure import configure_logging, get_logger
from circleai.logging.otel import (
    _normalize_otlp_endpoint,
    configure_otel,
    is_otel_configured,
    shutdown_otel,
)


def _reset_tracer_provider() -> None:
    """Clear the global OTel TracerProvider (test isolation only)."""
    trace._TRACER_PROVIDER = None
    trace._TRACER_PROVIDER_SET_ONCE._done = False


@pytest.fixture(autouse=True)
def reset_logging_and_otel_state() -> None:
    """Isolate tests from global logging and OTel configuration."""
    shutdown_otel()
    _reset_tracer_provider()
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(logging.WARNING)
    structlog.reset_defaults()
    yield
    shutdown_otel()
    _reset_tracer_provider()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    structlog.reset_defaults()


def _settings(
    *,
    log_dir: Path,
    log_level: str = "INFO",
    otel_enabled: bool = True,
    otel_endpoint: str = "http://localhost:4318",
) -> CircleAISettings:
    return CircleAISettings(
        log_level=log_level,
        log_dir=log_dir,
        log_to_stderr=False,
        otel_enabled=otel_enabled,
        otel_endpoint=otel_endpoint,
    )


def _read_jsonl(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_normalize_otlp_endpoint_appends_trace_path() -> None:
    assert _normalize_otlp_endpoint("http://localhost:4318") == "http://localhost:4318/v1/traces"
    assert (
        _normalize_otlp_endpoint("http://localhost:4318/v1/traces")
        == "http://localhost:4318/v1/traces"
    )


def test_otel_disabled_is_no_op(tmp_path: Path) -> None:
    """T-OTEL-02: disabled OTel must not crash startup or logging."""
    settings = _settings(log_dir=tmp_path, otel_enabled=False)
    configure_otel(settings)
    assert is_otel_configured() is False

    configure_logging(settings)
    get_logger("circleai.test").info("still_works")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    assert records[0]["event"] == "still_works"


def test_otel_enabled_installs_tracer_provider(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Enabled OTel installs a real TracerProvider without requiring live Alloy."""

    def _fake_exporter(*_args: object, **_kwargs: object) -> object:
        class _NoopExporter:
            def export(self, *_a: object, **_k: object) -> object:
                from opentelemetry.sdk.trace.export import SpanExportResult

                return SpanExportResult.SUCCESS

            def shutdown(self) -> None:
                return None

        return _NoopExporter()

    monkeypatch.setattr(
        "circleai.logging.otel.OTLPSpanExporter",
        _fake_exporter,
    )

    settings = _settings(log_dir=tmp_path, otel_enabled=True)
    configure_otel(settings)

    assert is_otel_configured() is True
    assert isinstance(trace.get_tracer_provider(), TracerProvider)


def test_log_includes_trace_ids_during_active_span(tmp_path: Path) -> None:
    """T-CORR-01: logs inside an active span carry matching trace_id/span_id."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    settings = _settings(log_dir=tmp_path)
    configure_logging(settings)

    tracer = trace.get_tracer("circleai.test")
    with tracer.start_as_current_span("tools/call orient") as span:
        span_context = span.get_span_context()
        expected_trace_id = format(span_context.trace_id, "032x")
        expected_span_id = format(span_context.span_id, "016x")

        get_logger("circleai.test").warning(
            "domain_rejection",
            code="illegal_actor",
            tool="orient",
        )

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["event"] == "domain_rejection"
    assert record["trace_id"] == expected_trace_id
    assert record["span_id"] == expected_span_id

    exported = exporter.get_finished_spans()
    assert len(exported) == 1
    assert exported[0].name == "tools/call orient"


def test_stdlib_logger_includes_trace_ids(tmp_path: Path) -> None:
    """stdlib-bridged logs inherit trace correlation fields."""
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    trace.set_tracer_provider(provider)

    settings = _settings(log_dir=tmp_path)
    configure_logging(settings)

    tracer = trace.get_tracer("circleai.test")
    with tracer.start_as_current_span("child.work") as span:
        span_context = span.get_span_context()
        expected_trace_id = format(span_context.trace_id, "032x")
        expected_span_id = format(span_context.span_id, "016x")
        logging.getLogger("circleai.hydrate").error("rehydrate_failed")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    assert records[0]["trace_id"] == expected_trace_id
    assert records[0]["span_id"] == expected_span_id
