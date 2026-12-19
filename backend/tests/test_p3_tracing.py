"""P3 OpenTelemetry tracing, sampling, PII redaction, and propagation tests."""

from __future__ import annotations

import pytest
from opentelemetry.trace import StatusCode

from app.core.tracing import (
    configure_tracing,
    extract_trace_headers,
    format_traceparent,
    inject_trace_headers,
    parse_traceparent,
    record_span_exception,
    resolve_trace_context,
    sanitize_span_attributes,
    should_sample,
    span_id_ctx,
    trace_id_ctx,
)


@pytest.mark.unit
def test_parse_valid_traceparent():
    tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    sid = "00f067aa0ba902b7"
    parsed = parse_traceparent(f"00-{tid}-{sid}-01")
    assert parsed == (tid, sid, "01")


@pytest.mark.unit
@pytest.mark.parametrize(
    "bad_header",
    [
        None,
        "",
        "invalid",
        "01-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01",
        "00-" + ("0" * 32) + "-00f067aa0ba902b7-01",
        "00-4bf92f3577b34da6a3ce929d0e0e4736-" + ("0" * 16) + "-01",
    ],
)
def test_parse_invalid_traceparent_returns_none(bad_header):
    assert parse_traceparent(bad_header) is None


@pytest.mark.unit
def test_resolve_trace_context_preserves_incoming_trace_id():
    incoming_tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    incoming_sid = "00f067aa0ba902b7"
    tid, new_sid, flags, out = resolve_trace_context(f"00-{incoming_tid}-{incoming_sid}-01")
    assert tid == incoming_tid
    assert len(new_sid) == 16
    assert new_sid != incoming_sid
    assert flags == "01"
    assert out == format_traceparent(tid, new_sid, flags)


@pytest.mark.unit
def test_sampling_strategy_respects_bounds():
    tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    assert should_sample(tid, 1.0) is True
    assert should_sample(tid, 0.0) is False


@pytest.mark.unit
def test_sanitize_span_attributes_redacts_sensitive_fields():
    sanitized = sanitize_span_attributes(
        {
            "http.method": "POST",
            "authorization": "Bearer secret",
            "user_email": "alice@example.com",
            "source_iban": "TN5910006035183598478831",
            "mfa_token": "123456",
            "http.status_code": 200,
        }
    )
    assert sanitized["http.method"] == "POST"
    assert sanitized["http.status_code"] == 200
    assert sanitized["authorization"] == "[REDACTED]"
    assert sanitized["user_email"] == "[REDACTED]"
    assert sanitized["source_iban"] == "[REDACTED]"
    assert sanitized["mfa_token"] == "[REDACTED]"  # noqa: S105


@pytest.mark.unit
def test_inject_and_extract_trace_headers_roundtrip():
    tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    sid = "00f067aa0ba902b7"
    t_tok = trace_id_ctx.set(tid)
    s_tok = span_id_ctx.set(sid)
    try:
        headers = inject_trace_headers({"event_type": "transfer.completed"})
        extracted = extract_trace_headers(headers)
        assert extracted is not None
        assert extracted[0] == tid
        assert extracted[1] == sid
    finally:
        span_id_ctx.reset(s_tok)
        trace_id_ctx.reset(t_tok)


@pytest.mark.unit
def test_record_span_exception_sets_error_status():
    class FakeSpan:
        def __init__(self):
            self.exceptions = []
            self.status = None

        def record_exception(self, exc):
            self.exceptions.append(exc)

        def set_status(self, status):
            self.status = status

    span = FakeSpan()
    err = RuntimeError("boom")
    record_span_exception(span, err)
    assert span.exceptions == [err]
    assert span.status.status_code == StatusCode.ERROR


@pytest.mark.unit
def test_configure_tracing_noop_without_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert configure_tracing() is False
