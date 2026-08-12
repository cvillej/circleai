"""Handler instrumentation: span attrs and selective warning/error logs."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

import structlog.contextvars
from opentelemetry.trace import Status, StatusCode, get_current_span

from circleai.config import get_settings
from circleai.logging.configure import get_logger
from circleai.logging.redaction import redact_payload

_ATTR_TOOL = "circleai.tool"
_ATTR_OK = "circleai.ok"
_ATTR_CODE = "circleai.code"
_ATTR_ACTOR = "circleai.actor"
_ATTR_SESSION_ID = "circleai.session_id"
_ATTR_EXPECTED_REVISION = "circleai.expected_revision"

_log = get_logger("circleai.instrument")


def _set_span_attrs(**attrs: object) -> None:
    span = get_current_span()
    if not span.is_recording():
        return
    for key, value in attrs.items():
        if value is not None:
            span.set_attribute(key, value)


def _set_entry_span_attrs(tool_name: str, kwargs: dict[str, Any]) -> None:
    attrs: dict[str, object] = {_ATTR_TOOL: tool_name}
    actor = kwargs.get("actor")
    if actor is not None:
        attrs[_ATTR_ACTOR] = str(actor)
    session_id = kwargs.get("session_id")
    if session_id is not None:
        attrs[_ATTR_SESSION_ID] = str(session_id)
    expected_revision = kwargs.get("expected_revision")
    if expected_revision is not None:
        attrs[_ATTR_EXPECTED_REVISION] = expected_revision
    _set_span_attrs(**attrs)


def _record_success() -> None:
    _set_span_attrs(**{_ATTR_OK: True})


def _record_rejection(code: str, message: str, tool_name: str) -> None:
    _set_span_attrs(**{_ATTR_OK: False, _ATTR_CODE: code})
    _log.warning(
        "tool_rejected",
        tool=tool_name,
        code=code,
        message=message,
    )


def _maybe_log_payload(tool_name: str, kwargs: dict[str, Any]) -> None:
    settings = get_settings()
    if settings.log_level.upper() != "DEBUG" or not settings.log_mcp_payload:
        return
    _log.debug(
        "tool_payload",
        tool=tool_name,
        args=redact_payload(kwargs),
    )


def _record_exception(exc: BaseException, tool_name: str) -> None:
    span = get_current_span()
    if span.is_recording():
        span.record_exception(exc)
        span.set_status(Status(StatusCode.ERROR, str(exc)))
    _log.error("tool_exception", tool=tool_name, exc_info=exc)


def with_instrumentation(
    tool_name: str,
    handler: Callable[..., dict[str, Any]],
) -> Callable[..., dict[str, Any]]:
    """Wrap a tool handler with span enrichment and selective warning/error logs."""

    @wraps(handler)
    def wrapper(ctx: object, **kwargs: Any) -> dict[str, Any]:
        structlog.contextvars.bind_contextvars(tool=tool_name)
        _set_entry_span_attrs(tool_name, kwargs)
        _maybe_log_payload(tool_name, kwargs)
        try:
            try:
                result = handler(ctx, **kwargs)
            except Exception as exc:
                _record_exception(exc, tool_name)
                raise
            if isinstance(result, dict):
                if result.get("ok") is True:
                    _record_success()
                elif result.get("ok") is False:
                    code = str(result.get("code", "unknown"))
                    message = str(result.get("message", ""))
                    _record_rejection(code, message, tool_name)
            return result
        finally:
            structlog.contextvars.unbind_contextvars("tool")

    return wrapper
