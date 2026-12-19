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

## 4. End-to-End Trace Correlation & Troubleshooting (Grafana Tempo)

Trace propagation spans the full path:
`React (fetchWithAuth traceparent)` -> `FastAPI (observability_and_security_middleware)` -> `PostgreSQL (SQLAlchemy query instrumentation)` -> `Redpanda (Outbox envelope trace_headers)` -> `Consumer (record_processed_event span)` -> `Grafana Tempo (http://tempo:3200)`.

### Scenario A: Investigating Slow Transfers
1. Open **FinGuard ? Financial Operations** in Grafana and locate spikes in *Transfer Processing Duration (p95)*.
2. Jump from the metric exemplar (`trace_id`) into **Tempo** (or search by `X-Trace-Id` returned by the API).
3. Compare child spans inside the trace:
   - Long `POST /transfers` before DB spans -> API validation, fraud scoring, or Redis rate-limit latency.
   - Long `finguard_db_query_duration_seconds` / SQLAlchemy spans -> PostgreSQL row lock contention (`SELECT ... FOR UPDATE`).

### Scenario B: Investigating Failed Event Publication
1. Check `OutboxDeadEvents` alert and **FinGuard ? Infrastructure** (*Outbox Pending & Dead Events* / *Outbox Retries*).
2. Query Tempo for the `trace_id` stored in the outbox envelope's `trace_headers.traceparent`.
3. Inspect the failing span's `ERROR` status and recorded exception event to distinguish Redpanda connectivity failures from schema validation errors.

### Scenario C: Investigating Delayed Fraud Processing
1. Open **FinGuard ? Fraud Operations** and compare *Fraud Model Processing Duration (p95)* across `engine="rules"` vs `engine="ml"`.
2. Open a slow trace in **Tempo** to confirm whether latency comes from ML model inference (`ml_risk.py`) or database feature lookups.
