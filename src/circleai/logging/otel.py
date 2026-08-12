"""OpenTelemetry TracerProvider setup and log correlation for CircleAI."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import TYPE_CHECKING
from urllib.parse import urlparse

from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import get_current_span

if TYPE_CHECKING:
    from circleai.config import CircleAISettings

_SERVICE_NAME = "circleai-mcp"
_CONFIGURED = False
_PROVIDER: TracerProvider | None = None


def get_tracer() -> trace.Tracer:
    """Return the CircleAI application tracer (no-op when OTel is disabled)."""
    return trace.get_tracer("circleai")


@contextmanager
def start_span(name: str) -> Iterator[trace.Span]:
    """Start a named child span under the current trace context."""
    with get_tracer().start_as_current_span(name) as span:
        yield span


def add_trace_context(
    _logger: object,
    _method_name: str,
    event_dict: dict[str, object],
) -> dict[str, object]:
    """Inject ``trace_id`` and ``span_id`` from the active OTel span when valid."""
    span_context = get_current_span().get_span_context()
    if span_context.is_valid:
        event_dict["trace_id"] = format(span_context.trace_id, "032x")
        event_dict["span_id"] = format(span_context.span_id, "016x")
    return event_dict


def _normalize_otlp_endpoint(endpoint: str) -> str:
    """Ensure OTLP HTTP trace export path is present."""
    parsed = urlparse(endpoint)
    if parsed.path in ("", "/"):
        return f"{endpoint.rstrip('/')}/v1/traces"
    return endpoint


def _build_resource(settings: CircleAISettings) -> Resource:
    attributes: dict[str, str] = {"service.name": _SERVICE_NAME}
    if settings.repo_root is not None:
        attributes["service.instance.id"] = str(settings.repo_root)
    else:
        from circleai.config import find_repo_root

        attributes["service.instance.id"] = str(find_repo_root())
    return Resource.create(attributes)


def configure_otel(settings: CircleAISettings | None = None) -> None:
    """Install TracerProvider + OTLP exporter when OTel is enabled."""
    global _CONFIGURED, _PROVIDER

    if settings is None:
        from circleai.config import get_settings

        settings = get_settings()

    if not settings.otel_enabled:
        return

    if _CONFIGURED:
        return

    resource = _build_resource(settings)
    provider = TracerProvider(resource=resource)
    exporter = OTLPSpanExporter(endpoint=_normalize_otlp_endpoint(settings.otel_endpoint))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _PROVIDER = provider
    _CONFIGURED = True


def shutdown_otel() -> None:
    """Flush and shut down the configured TracerProvider."""
    global _CONFIGURED, _PROVIDER

    if _PROVIDER is not None:
        _PROVIDER.shutdown()
        _PROVIDER = None
    _CONFIGURED = False


def is_otel_configured() -> bool:
    """Return whether ``configure_otel`` has installed a TracerProvider."""
    return _CONFIGURED
