"""P3 Prometheus metrics semantics and cardinality/privacy guard tests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from prometheus_client import Counter, Gauge, Histogram

from app.core import metrics

FORBIDDEN_LABELS = {"user_id", "account_id", "transaction_id", "email", "token", "ip"}


@pytest.mark.unit
def test_required_p3_metrics_exist_with_correct_types():
    assert isinstance(metrics.TRANSACTIONS_TOTAL, Counter)
    assert isinstance(metrics.TRANSACTION_FAILURES_TOTAL, Counter)
    assert isinstance(metrics.TRANSACTION_DURATION_SECONDS, Histogram)
    assert isinstance(metrics.FRAUD_ALERTS_TOTAL, Counter)
    assert isinstance(metrics.FRAUD_MODEL_DURATION_SECONDS, Histogram)
    assert isinstance(metrics.FRAUD_DECISIONS_TOTAL, Counter)
    assert isinstance(metrics.OUTBOX_PENDING_EVENTS, Gauge)
    assert isinstance(metrics.OUTBOX_PUBLISH_FAILURES_TOTAL, Counter)
    assert isinstance(metrics.OUTBOX_PUBLISHED_TOTAL, Counter)
    assert isinstance(metrics.OUTBOX_RETRY_ATTEMPTS_TOTAL, Counter)
    assert isinstance(metrics.DB_POOL_SIZE, Gauge)
    assert isinstance(metrics.DB_POOL_CHECKED_OUT, Gauge)
    assert isinstance(metrics.DB_POOL_OVERFLOW, Gauge)
    assert isinstance(metrics.DB_QUERY_DURATION_SECONDS, Histogram)


@pytest.mark.unit
def test_no_high_cardinality_or_sensitive_labels():
    for name in dir(metrics):
        obj = getattr(metrics, name)
        if isinstance(obj, (Counter, Gauge, Histogram)):
            overlap = FORBIDDEN_LABELS.intersection(set(obj._labelnames))
            assert not overlap, f"Metric {name} uses forbidden labels: {overlap}"


@pytest.mark.unit
def test_collect_db_pool_metrics_and_render():
    fake_engine = SimpleNamespace(
        pool=SimpleNamespace(size=lambda: 10, checkedout=lambda: 3, overflow=lambda: 1)
    )
    metrics.collect_db_pool_metrics(fake_engine)
    payload, content_type = metrics.render_prometheus_metrics()
    text = payload.decode("utf-8")
    assert "text/plain" in content_type
    assert "finguard_db_pool_size 10.0" in text
    assert "finguard_db_pool_checked_out 3.0" in text
    assert "finguard_db_pool_overflow 1.0" in text
    assert "finguard_transactions_total" in text
    assert "finguard_outbox_pending_events" in text
