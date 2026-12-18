"""P3 OpenTelemetry tracing and W3C traceparent propagation tests."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.tracing import (
    configure_tracing,
    format_traceparent,
    parse_traceparent,
    resolve_trace_context,
)
from app.main import app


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
def test_configure_tracing_noop_without_endpoint(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    assert configure_tracing() is False


@pytest.mark.integration
def test_health_propagates_traceparent_and_trace_id_headers():
    incoming_tid = "4bf92f3577b34da6a3ce929d0e0e4736"
    incoming_sid = "00f067aa0ba902b7"
    with TestClient(app) as client:
        resp = client.get("/health", headers={"traceparent": f"00-{incoming_tid}-{incoming_sid}-01"})
        assert resp.status_code == 200
        assert resp.headers.get("X-Trace-Id") == incoming_tid
        parsed = parse_traceparent(resp.headers.get("traceparent"))
        assert parsed is not None
        assert parsed[0] == incoming_tid
        assert parsed[1] != incoming_sid
