"""OpenTelemetry tracing, W3C Trace Context propagation, sampling, and PII redaction."""

from __future__ import annotations

import logging
import os
import re
import secrets
import time
from contextvars import ContextVar
from typing import Any

from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode

logger = logging.getLogger(__name__)

_TRACEPARENT_RE = re.compile(r"^00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})$")
_ZERO_TRACE_ID = "0" * 32
_ZERO_SPAN_ID = "0" * 16

_SENSITIVE_KEY_PARTS = (
    "password",
    "passwd",
    "token",
    "secret",
    "authorization",
    "cookie",
    "iban",
    "card",
    "email",
    "ssn",
    "mfa",
    "totp",
    "api_key",
)

trace_id_ctx: ContextVar[str] = ContextVar("trace_id", default="")
span_id_ctx: ContextVar[str] = ContextVar("span_id", default="")


def generate_trace_id() -> str:
    return secrets.token_hex(16)


def generate_span_id() -> str:
    return secrets.token_hex(8)


def get_sample_rate() -> float:
    raw = os.getenv("OTEL_TRACES_SAMPLER_ARG", "1.0").strip()
    try:
        rate = float(raw)
    except ValueError:
        return 1.0
    return max(0.0, min(1.0, rate))


def should_sample(trace_id: str, sample_rate: float | None = None) -> bool:
    rate = get_sample_rate() if sample_rate is None else max(0.0, min(1.0, sample_rate))
    if rate >= 1.0:
        return True
    if rate <= 0.0:
        return False
    try:
        bucket = int(trace_id[-8:], 16) / 0xFFFFFFFF
    except ValueError:
        return False
    return bucket < rate


def sanitize_span_attributes(attrs: dict[str, Any]) -> dict[str, Any]:
    """Redact sensitive keys so credentials and PII never enter trace attributes."""
    clean: dict[str, Any] = {}
    for key, value in attrs.items():
        lowered = key.lower()
        if any(part in lowered for part in _SENSITIVE_KEY_PARTS):
            clean[key] = "[REDACTED]"
        else:
            clean[key] = value
    return clean


def record_span_exception(span: Any, exc: BaseException) -> None:
    """Record an exception event and mark the span status as ERROR."""
    try:
        span.record_exception(exc)
        span.set_status(Status(StatusCode.ERROR, str(exc)))
    except Exception as inner_exc:
        logger.debug("Failed to record span exception: %s", inner_exc)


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
        trace_id = generate_trace_id()
        flags = "01" if should_sample(trace_id) else "00"
    span_id = generate_span_id()
    return trace_id, span_id, flags, format_traceparent(trace_id, span_id, flags)


def inject_trace_headers(headers: dict[str, str] | None = None) -> dict[str, str]:
    """Attach active W3C traceparent header to outbound async event/message metadata."""
    out = dict(headers) if headers else {}
    tid = trace_id_ctx.get()
    sid = span_id_ctx.get()
    if tid and sid:
        out["traceparent"] = format_traceparent(tid, sid, "01" if should_sample(tid) else "00")
    return out


def extract_trace_headers(headers: dict[str, Any] | None) -> tuple[str, str, str] | None:
    """Extract trace context from inbound event/message metadata."""
    if not headers:
        return None
    raw = headers.get("traceparent")
    return parse_traceparent(str(raw)) if raw is not None else None


def instrument_sqlalchemy_engine(engine: Any) -> None:
    """Record SQLAlchemy query operation durations without capturing SQL parameters/PII."""
    from sqlalchemy import event

    from app.core.metrics import DB_QUERY_DURATION_SECONDS

    if getattr(engine, "_finguard_traced", False):
        return

    @event.listens_for(engine, "before_cursor_execute")
    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        conn.info.setdefault("_fg_query_start", []).append(time.perf_counter())

    @event.listens_for(engine, "after_cursor_execute")
    def _after_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        starts = conn.info.get("_fg_query_start")
        if not starts:
            return
        elapsed = max(0.0, time.perf_counter() - starts.pop())
        op = (statement.lstrip().split(" ", 1)[0] or "OTHER").upper()
        if op not in {"SELECT", "INSERT", "UPDATE", "DELETE"}:
            op = "OTHER"
        DB_QUERY_DURATION_SECONDS.labels(operation=op).observe(elapsed)

    engine._finguard_traced = True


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
