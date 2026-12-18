# FinGuard Testing Architecture

FinGuard enforces automated quality gates across unit, integration, security, concurrency, container-backed, and end-to-end layers before code reaches `main`.

## 1. Backend Testing (`pytest` + `coverage.py`)

Configured in `backend/pytest.ini` and `backend/pyproject.toml`:

- **Markers**: `unit`, `integration`, `security`, `concurrency`, `testcontainers`.
- **Branch Coverage**: `[tool.coverage.run]` enables `branch = true` over `app/`. CI generates `coverage.xml` and `htmlcov/` and uploads both in the `backend-coverage` artifact.

## 2. Disposable Testcontainers Suite

`backend/tests/test_p2_testcontainers_integration.py` spins up ephemeral containers via `testcontainers`:

- **PostgreSQL 16 (`PostgresContainer`)**: Runs `alembic upgrade head`, verifies migrated tables, and validates transaction rollback integrity.
- **Redis 7 (`RedisContainer`)**: Verifies live Redis token revocation (`tokens.py`) and rate-limit connectivity (`rate_limit.py`).
- **Redpanda (`RedpandaContainer`)**: Verifies Kafka-compatible event publishing and consumption.

Tests skip gracefully if no Docker socket is reachable (e.g., nested containers) and run automatically in CI (`testcontainers-tests`).

## 3. Concurrency & Race-Condition Suite

`backend/tests/test_p2_concurrency_suite.py` synchronizes worker threads with `threading.Barrier` against PostgreSQL:

- Two simultaneous `80.000 TND` transfers against a `100.000 TND` balance (one `201`, one rejection, `20.000 TND` remaining).
- Five parallel requests sharing one `Idempotency-Key` (at most one debit).
- Four parallel refund requests on a single transfer (exactly one refund).
- Simultaneous bidirectional `A -> B` and `B -> A` transfers (no deadlock, strict fund conservation).

## 4. Frontend Unit & Playwright E2E Testing

- **Unit & Component Tests (`vitest`)**: `npm test -- --run` covers state, API contracts, accessibility, transfers, and role gating.
- **Playwright E2E (`frontend/e2e/finguard.spec.ts`)**: Configured in `frontend/playwright.config.ts` with `trace: 'retain-on-failure'`, `screenshot: 'only-on-failure'`, `video: 'retain-on-failure'`, and HTML reporting. CI runs `frontend-e2e` and uploads `playwright-report/` and `test-results/`.
