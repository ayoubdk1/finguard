"""OpenTelemetry tracing and W3C Trace Context propagation helpers."""

from __future__ import annotations

import logging
import os
import re
import secrets
from contextvars import ContextVar
from typing import Any

from opentelemetry import trace

logger = logging.getLogger(__name__)

_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
_ZERO_TRACE_ID = "0" * 32
_ZERO_SPAN_ID = "0" * 16

trace_id_ctx: ContextVar[str] = ContextVar("trace_id", default="")
span_id_ctx: ContextVar[str] = ContextVar("span_id", default="")


def generate_trace_id() -> str:
    return secrets.token_hex(16)


def generate_span_id() -> str:
    return secrets.token_hex(8)


def parse_traceparent(header: str | None) -> tuple[str, str, str] | None:
    """Parse a W3C traceparent header returning (trace_id, parent_span_id, flags)."""
    if not header:
        return None
    match = _TRACEPARENT_RE.fullmatch(header.strip().lower())
    if not match:
        return None
    trace_id, span_id, flags = match.groups()
    if trace_id == _ZERO_TRACE_ID or span_id == _ZERO_SPAN_ID:
        return None
    return trace_id, span_id, flags


def format_traceparent(trace_id: str, span_id: str, flags: str = "01") -> str:
    return f"00-{trace_id}-{span_id}-{flags}"


def resolve_trace_context(header: str | None) -> tuple[str, str, str, str]:
    """Return (trace_id, new_span_id, flags, outbound_traceparent)."""
    parsed = parse_traceparent(header)
    if parsed is not None:
        trace_id, _parent_span_id, flags = parsed
    else:
        trace_id, flags = generate_trace_id(), "01"
    span_id = generate_span_id()
    return trace_id, span_id, flags, format_traceparent(trace_id, span_id, flags)


def get_tracer(name: str = "finguard.api") -> Any:
    return trace.get_tracer(name)


def configure_tracing(service_name: str = "finguard-backend") -> bool:
    """Optionally configure OTLP tracing if opentelemetry-sdk is installed."""
    endpoint = os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    if not endpoint:
        return False
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor

        provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
        provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
        trace.set_tracer_provider(provider)
        logger.info("Configured OpenTelemetry OTLP exporter for %s -> %s", service_name, endpoint)
        return True
    except ImportError:
        logger.warning(
            "OTEL_EXPORTER_OTLP_ENDPOINT is set (%s) but opentelemetry-sdk/otlp exporter is not installed; continuing with API-only tracing.",
            endpoint,
        )
        return False
