"""Tests for DEBUG payload redaction (L08, T-RED-01)."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import pytest
import structlog

from circleai.config import CircleAISettings
from circleai.logging.configure import configure_logging
from circleai.logging.instrument import with_instrumentation
from circleai.logging.otel import shutdown_otel
from circleai.logging.redaction import redact_payload
from circleai.transition_api.context import TransitionContext
from circleai.transition_api.handlers import with_request_context


def _reset_tracer_provider() -> None:
    from opentelemetry import trace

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


def _settings(
    *,
    log_dir: Path,
    log_level: str = "DEBUG",
    log_mcp_payload: bool = False,
) -> CircleAISettings:
    return CircleAISettings(
        log_level=log_level,
        log_dir=log_dir,
        log_to_stderr=False,
        log_mcp_payload=log_mcp_payload,
        otel_enabled=False,
    )


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _register_like_handler(name: str, handler, monkeypatch: pytest.MonkeyPatch, settings: CircleAISettings):
    monkeypatch.setattr("circleai.logging.instrument.get_settings", lambda: settings)
    return with_request_context(with_instrumentation(name, handler))


def test_redact_payload_scrubs_secrets_and_file_bundle() -> None:
    """T-RED-01: secrets and file_bundle bodies never appear in redacted output."""
    payload = {
        "actor": "agent",
        "password": "super-secret",
        "database_url": "postgresql://user:pass@localhost/db",
        "authorization": "Bearer tok",
        "file_bundle": [
            {
                "path": ".circleai/plan.json",
                "content": "sensitive plan body",
                "sha256": "abc123",
            }
        ],
        "notes": "x" * 300,
    }
    redacted = redact_payload(payload)

    assert redacted["actor"] == "agent"
    assert redacted["password"] == "<omitted>"
    assert redacted["database_url"] == "<omitted>"
    assert redacted["authorization"] == "<omitted>"
    assert redacted["file_bundle"] == "<omitted>"
    assert "sensitive plan body" not in json.dumps(redacted)
    assert "super-secret" not in json.dumps(redacted)
    assert "postgresql://" not in json.dumps(redacted)
    assert "…<300 chars>" in redacted["notes"]


def test_t_red_01_payload_flag_false_no_args_dump(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With log_mcp_payload=false, DEBUG does not dump tool args."""
    settings = _settings(log_dir=tmp_path, log_level="DEBUG", log_mcp_payload=False)
    configure_logging(settings)

    def _success(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}

    wrapped = _register_like_handler("orient", _success, monkeypatch, settings)
    ctx = TransitionContext.from_repo(Path("."))
    wrapped(
        ctx,
        actor="agent",
        password="should-not-appear",
        file_bundle=[{"path": "x", "content": "secret", "sha256": "deadbeef"}],
    )

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert records == []


def test_t_red_01_payload_flag_true_emits_redacted_debug(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With log_mcp_payload=true and DEBUG, emit redacted arg summary only."""
    settings = _settings(log_dir=tmp_path, log_level="DEBUG", log_mcp_payload=True)
    configure_logging(settings)

    def _success(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}

    wrapped = _register_like_handler("complete_slice", _success, monkeypatch, settings)
    ctx = TransitionContext.from_repo(Path("."))
    wrapped(
        ctx,
        actor="agent",
        session_id="sess-1",
        api_key="key-should-not-leak",
        file_bundle=[{"path": ".circleai/x", "content": "bundle-secret", "sha256": "abc"}],
    )

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    record = records[0]
    assert record["level"] == "debug"
    assert record["event"] == "tool_payload"
    assert record["tool"] == "complete_slice"

    rendered = json.dumps(record)
    assert "key-should-not-leak" not in rendered
    assert "bundle-secret" not in rendered
    assert record["args"]["api_key"] == "<omitted>"
    assert record["args"]["file_bundle"] == "<omitted>"
    assert record["args"]["actor"] == "agent"
    assert record["args"]["session_id"] == "sess-1"


def test_payload_not_logged_when_level_info(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Even with log_mcp_payload=true, INFO level suppresses payload DEBUG log."""
    settings = _settings(log_dir=tmp_path, log_level="INFO", log_mcp_payload=True)
    configure_logging(settings)

    def _success(_ctx: TransitionContext, **_kwargs: Any) -> dict[str, Any]:
        return {"ok": True}

    wrapped = _register_like_handler("orient", _success, monkeypatch, settings)
    ctx = TransitionContext.from_repo(Path("."))
    wrapped(ctx, actor="agent", token="hidden")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert records == []
