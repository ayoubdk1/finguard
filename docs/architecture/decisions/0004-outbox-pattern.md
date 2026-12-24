# 0004 ? Transactional Outbox Pattern

- **Status:** Accepted
- **Date:** 2026-12-24

## Context & Engineering Problem
Publishing to Redpanda directly inside a FastAPI request handler creates a dual-write problem: the PostgreSQL commit can succeed while the broker publish fails (lost event), or vice versa (ghost event).

## Considered Alternatives
- **Direct publish after DB commit**: Fast, but crashes or network blips silently drop events.
- **Two-phase commit (2PC)**: Strong consistency, but poor availability, high latency, and unsupported across Postgres + Kafka/Redpanda.
- **CDC (e.g., Debezium)**: Zero polling, but adds heavy connector infrastructure for the current project scale.

## Chosen Solution
Persist domain changes and an **`outbox_events`** row (`status = PENDING`, `aggregate_id`, `correlation_id`) inside the **same PostgreSQL transaction**, then relay events asynchronously via the `outbox-publisher` worker.

## Technical Justification
Guarantees atomic persistence with zero dual-write drift. The worker attaches W3C trace headers, retries transient failures, transitions events to `PUBLISHED` or `DEAD`, and exports `OUTBOX_PENDING_EVENTS` metrics to Prometheus.

## Consequences & Trade-offs
- **Positive:** Reliable at-least-once delivery with full observability and dead-letter visibility.
- **Trade-off:** Introduces slight publish latency (polling interval) and requires idempotent consumers plus periodic cleanup/archiving of published rows.
