# Architecture Overview & Auth Flow

FinGuard follows a layered architecture: **Browser -> Nginx Reverse Proxy -> FastAPI Backend -> PostgreSQL / Redis / Redpanda**, with Prometheus, Grafana, and Tempo for observability.

## Component Responsibilities
- **React / TypeScript (Nginx)**: SPA UI, in-memory JWT access tokens, W3C `traceparent` propagation.
- **FastAPI Backend**: Auth/MFA, double-entry ledger, fraud scoring, OpenTelemetry tracing, and `/metrics`.
- **PostgreSQL 16**: Source of truth for accounts, transactions, immutable `ledger_entries`, `audit_log`, and `outbox_events`.
- **Redis 7**: Access token `jti` revocation and failure-only rate limiting.
- **Redpanda**: Kafka-compatible event streaming fed by `outbox-publisher`.

## Authentication & Authorization Flow
1. Users authenticate via `/auth/login` (Argon2id + constant-time check) and optional `/auth/mfa/login`.
2. Short-lived JWT access tokens (`15m`) stay in memory only; refresh tokens use `httpOnly; SameSite=Strict` cookies with single-use rotation and reuse detection.
3. Logout revokes the access token `jti` in Redis.
4. RBAC enforces `CUSTOMER` vs `ADMIN` access; see [Token & Auth Threat Model](../threat-model.md) and [STRIDE Threat Model](../stride-threat-model.md).
