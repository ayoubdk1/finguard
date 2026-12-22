# Event-Driven Design

FinGuard uses the **Transactional Outbox Pattern** to guarantee atomic database writes and reliable event delivery to Redpanda.

1. API transactions write business rows and an `outbox_events` record (`PENDING`) in the same PostgreSQL commit.
2. The `outbox-publisher` worker polls `PENDING` events, attaches W3C trace context (`inject_trace_headers`), publishes to Redpanda, and marks rows `PUBLISHED` (or `DEAD` after retries).
3. Consumers track processed event IDs for idempotency.

See [Event Contracts](../event-contracts.md) for schemas and topic conventions.
