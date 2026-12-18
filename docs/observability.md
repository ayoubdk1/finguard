# FinGuard Observability (Metrics, Alerts & Distributed Tracing)

## 1. Prometheus Metrics & Alerts

- **Endpoint**: `GET /metrics` exposes Prometheus-formatted metrics from `backend/app/core/metrics.py`.
- **Alert Rules** (`monitoring/prometheus/alerts.yml`):
  - `High5xxRate` (critical): 5xx error ratio above 5% for 2m.
  - `HighP95Latency` (warning): HTTP p95 latency above 1.0s for 5m.
  - `OutboxDeadEvents` (critical): `finguard_outbox_dead_count > 0` for 1m.
  - `LedgerReconciliationImbalance` (critical): `finguard_ledger_reconciliation_imbalance != 0` for 1m.
  - `RateLimitSpike` (warning): rate-limit 429 rejections above 1 req/s for 2m.

## 2. Grafana Dashboards

- Provisioning lives under `monitoring/grafana/provisioning/` (Prometheus datasource + dashboard loader).
- Overview dashboard: `monitoring/grafana/dashboards/finguard-overview.json`.

## 3. OpenTelemetry & Distributed Tracing

- Implemented in `backend/app/core/tracing.py` using `opentelemetry-api` (already locked in `backend/requirements.lock`).
- Every HTTP request in `backend/app/main.py` extracts or generates a W3C `traceparent` header, creates an OpenTelemetry span with `http.method`, `http.target`, `finguard.request_id`, `finguard.trace_id`, and `http.status_code`, and returns both `X-Trace-Id` and `traceparent`.
- To enable OTLP export in staging/production, install `opentelemetry-sdk` + `opentelemetry-exporter-otlp-proto-http` and set `OTEL_EXPORTER_OTLP_ENDPOINT`.
