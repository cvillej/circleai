"""structlog + stdlib logging bootstrap for CircleAI processes."""

from __future__ import annotations

import logging
import sys
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import TYPE_CHECKING

import structlog

if TYPE_CHECKING:
    from circleai.config import CircleAISettings

_CONFIGURED = False
_LOG_FILE_NAME = "circleai.jsonl"


def _parse_log_level(level_name: str) -> int:
    numeric = logging.getLevelNamesMapping().get(level_name.upper())
    if numeric is None:
        msg = f"Invalid log level: {level_name!r}"
        raise ValueError(msg)
    return numeric


from circleai.logging.otel import add_trace_context


def _shared_processors() -> list[structlog.types.Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        add_trace_context,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]


def _json_renderer() -> structlog.types.Processor:
    return structlog.processors.JSONRenderer()


def _clear_root_handlers() -> None:
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()


def configure_logging(settings: CircleAISettings | None = None) -> None:
    """Install structlog + stdlib bridge with JSONL file and optional stderr sinks.

    Safe to call more than once: existing root handlers are replaced, not duplicated.
    Never writes to stdout (stdio MCP safety).
    """
    global _CONFIGURED

    if settings is None:
        from circleai.config import get_settings

        settings = get_settings()

    log_dir = Path(settings.log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / _LOG_FILE_NAME

    level = _parse_log_level(settings.log_level)

    shared = _shared_processors()
    json_renderer = _json_renderer()

    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            json_renderer,
        ],
    )

    _clear_root_handlers()

    file_handler = TimedRotatingFileHandler(
        filename=log_file,
        when="midnight",
        interval=1,
        backupCount=7,
        encoding="utf-8",
        utc=True,
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(level)

    root = logging.getLogger()
    root.setLevel(level)
    root.addHandler(file_handler)

    if settings.log_to_stderr:
        stderr_handler = logging.StreamHandler(sys.stderr)
        stderr_handler.setFormatter(formatter)
        stderr_handler.setLevel(level)
        root.addHandler(stderr_handler)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            add_trace_context,
            structlog.stdlib.filter_by_level,
            structlog.stdlib.add_logger_name,
            structlog.stdlib.add_log_level,
            structlog.stdlib.PositionalArgumentsFormatter(),
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )

    _CONFIGURED = True


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    """Return a structlog logger bound to the stdlib bridge."""
    return structlog.get_logger(name)


def is_configured() -> bool:
    """Return whether ``configure_logging`` has completed at least once."""
    return _CONFIGURED
