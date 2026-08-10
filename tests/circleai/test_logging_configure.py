"""Tests for circleai.logging bootstrap (L02 / T-LOG-01..03)."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
import structlog

from circleai.config import CircleAISettings
from circleai.logging.configure import configure_logging, get_logger


@pytest.fixture(autouse=True)
def reset_logging_state() -> None:
    """Isolate tests from global logging configuration."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(logging.WARNING)
    structlog.reset_defaults()
    yield
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    structlog.reset_defaults()


def _settings(*, log_dir: Path, log_level: str = "INFO", log_to_stderr: bool = False) -> CircleAISettings:
    return CircleAISettings(
        log_level=log_level,
        log_dir=log_dir,
        log_to_stderr=log_to_stderr,
    )


def _read_jsonl(path: Path) -> list[dict]:
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def test_configure_writes_jsonl_line(tmp_path: Path) -> None:
    """T-LOG-01: configure + emit → JSON line in log dir."""
    settings = _settings(log_dir=tmp_path)
    configure_logging(settings)

    logger = get_logger("circleai.test")
    logger.info("bootstrap_ok", component="test")

    log_file = tmp_path / "circleai.jsonl"
    assert log_file.is_file()

    records = _read_jsonl(log_file)
    assert len(records) == 1
    record = records[0]
    assert record["event"] == "bootstrap_ok"
    assert record["level"] == "info"
    assert record["component"] == "test"
    assert "timestamp" in record


def test_level_filtering(tmp_path: Path) -> None:
    """T-LOG-02: WARNING suppresses DEBUG/INFO."""
    settings = _settings(log_dir=tmp_path, log_level="WARNING")
    configure_logging(settings)

    logger = get_logger("circleai.test")
    logger.debug("debug_hidden")
    logger.info("info_hidden")
    logger.warning("warning_visible")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    assert records[0]["event"] == "warning_visible"
    assert records[0]["level"] == "warning"


def test_no_stdout_writes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """T-LOG-03: configure and emit never write to stdout."""
    settings = _settings(log_dir=tmp_path, log_to_stderr=True)
    configure_logging(settings)

    logger = get_logger("circleai.test")
    logger.info("stderr_only")

    captured = capsys.readouterr()
    assert captured.out == ""


def test_configure_is_idempotent(tmp_path: Path) -> None:
    """Second configure_logging call must not duplicate handlers."""
    settings = _settings(log_dir=tmp_path)
    configure_logging(settings)
    configure_logging(settings)

    logger = get_logger("circleai.test")
    logger.info("once")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    assert records[0]["event"] == "once"


def test_stdlib_logger_uses_json_bridge(tmp_path: Path) -> None:
    """stdlib logging.getLogger output lands in the same JSONL file."""
    settings = _settings(log_dir=tmp_path)
    configure_logging(settings)

    stdlib_logger = logging.getLogger("circleai.hydrate")
    stdlib_logger.info("rehydrate_from_repo")

    records = _read_jsonl(tmp_path / "circleai.jsonl")
    assert len(records) == 1
    assert records[0]["event"] == "rehydrate_from_repo"
    assert records[0]["logger"] == "circleai.hydrate"


def test_stderr_receives_json_when_enabled(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    settings = _settings(log_dir=tmp_path, log_to_stderr=True)
    configure_logging(settings)

    logger = get_logger("circleai.test")
    logger.warning("on_stderr")

    captured = capsys.readouterr()
    assert captured.out == ""
    stderr_text = captured.err.strip()
    assert stderr_text
    payload = json.loads(stderr_text)
    assert payload["event"] == "on_stderr"
    assert payload["level"] == "warning"
