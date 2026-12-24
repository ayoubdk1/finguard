# 0003 ? Redpanda for Event Processing

- **Status:** Accepted
- **Date:** 2026-12-24

## Context & Engineering Problem
FinGuard needs durable, replayable, asynchronous event streaming for fraud scoring, notifications, and audit/monitoring consumers without coupling slow downstream work to transfer API latency.

## Considered Alternatives
- **Apache Kafka + ZooKeeper/KRaft**: Industry standard, but heavier JVM memory footprint and more complex local Docker/student setup.
- **Redis Pub/Sub**: Lightweight, but fire-and-forget without durable log replay.
- **Synchronous HTTP calls between services**: Simple, but fragile?any downstream outage breaks transfers.

## Chosen Solution
Use **Redpanda** (Kafka-API-compatible single-binary broker) with W3C `traceparent` propagation.

## Technical Justification
Redpanda speaks the Kafka protocol so existing clients and Testcontainers work directly, while offering fast startup, no JVM/ZooKeeper overhead, and durable replayable topics ideal for both production and student laptops/Codespaces.

## Consequences & Trade-offs
- **Positive:** Lower resource usage, Kafka ecosystem compatibility, and replayable event history.
- **Trade-off:** Smaller third-party ops ecosystem than vanilla Apache Kafka; consumers must remain idempotent because delivery is at-least-once.
