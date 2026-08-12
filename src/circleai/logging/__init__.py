"""Structured logging bootstrap for CircleAI."""

from circleai.logging.configure import configure_logging, get_logger, is_configured
from circleai.logging.otel import (
    configure_otel,
    get_tracer,
    is_otel_configured,
    shutdown_otel,
    start_span,
)

__all__ = [
    "configure_logging",
    "configure_otel",
    "get_logger",
    "get_tracer",
    "is_configured",
    "is_otel_configured",
    "shutdown_otel",
    "start_span",
]
