"""Request-scoped correlation context for CircleAI tool calls."""

from __future__ import annotations

from collections.abc import Generator
from contextlib import contextmanager
from uuid import uuid4

import structlog.contextvars
from opentelemetry.trace import get_current_span

_REQUEST_ID_ATTR = "circleai.request_id"


def bind_request_id(request_id: str | None = None) -> str:
    """Bind ``request_id`` to structlog contextvars and return the id."""
    bound_id = request_id if request_id is not None else uuid4().hex
    structlog.contextvars.bind_contextvars(request_id=bound_id)
    return bound_id


def clear_request_context() -> None:
    """Remove request-scoped contextvars so they cannot leak across calls."""
    structlog.contextvars.unbind_contextvars("request_id")


def set_request_id_span_attribute(request_id: str) -> None:
    """Set ``circleai.request_id`` on the active span when recording."""
    span = get_current_span()
    if span.is_recording():
        span.set_attribute(_REQUEST_ID_ATTR, request_id)


@contextmanager
def request_context(request_id: str | None = None) -> Generator[str, None, None]:
    """Bind request context for the duration of a tool call."""
    bound_id = bind_request_id(request_id)
    set_request_id_span_attribute(bound_id)
    try:
        yield bound_id
    finally:
        clear_request_context()
