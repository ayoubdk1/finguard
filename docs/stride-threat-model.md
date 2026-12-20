# FinGuard STRIDE Threat Model & FinTech Attack-Surface Analysis

## 1. Sensitive Assets Inventory
| Asset ID | Asset | Sensitivity | Primary Store | Security Objectives |
|----------|-------|-------------|---------------|---------------------|
| **A-01** | Financial records & account balances | Critical | PostgreSQL (`accounts`, `account_balances`, `transactions`) | Integrity, Confidentiality, Availability |
| **A-02** | Immutable ledger entries | Critical | PostgreSQL (`ledger_entries`) | Integrity (double-entry, append-only), Non-repudiation |
| **A-03** | User credentials & MFA secrets | Critical | PostgreSQL (`users`, Argon2id hashes, encrypted TOTP seeds) | Confidentiality, Integrity |
| **A-04** | Access & refresh tokens / sessions | High | In-memory SPA (access JWT), `httpOnly` cookie & PostgreSQL (`refresh_tokens`), Redis (revoked `jti`s) | Confidentiality, Revocability |
| **A-05** | Fraud alerts, ML models & risk scores | High | PostgreSQL (`fraud_alerts`), `backend/models/*.joblib` | Integrity, Confidentiality, Auditability |
| **A-06** | Domain events & outbox messages | High | PostgreSQL (`outbox_events`, `processed_events`), Redpanda topics | Integrity, Idempotency, Traceability |

## 2. Trust Boundaries
1. **TB-1: React SPA (Browser) -> Nginx Reverse Proxy** ? Untrusted public network; TLS termination, CSP headers, `X-Forwarded-For` overwrite (`$remote_addr`), `httpOnly; SameSite=Strict` refresh cookies, W3C `traceparent`.
2. **TB-2: Nginx -> FastAPI Backend** ? Internal Docker network; backend port unpublished externally, JWT authentication + RBAC dependency enforcement on all non-public routes.
3. **TB-3: FastAPI -> PostgreSQL** ? Authenticated DB connection pool with `lock_timeout=3000`, `statement_timeout=10000`, append-only DB triggers, and SHA-256 hash-chained `audit_log`.
4. **TB-4: FastAPI -> Redis** ? Password-protected internal service; fail-closed token revocation in production / when `FINGUARD_REDIS_URL` is configured, distributed rate limiting.
5. **TB-5: FastAPI / Outbox Publisher -> Redpanda -> Consumer** ? Asynchronous event boundary; transactional outbox pattern, envelope schema validation (`validate_transfer_event`), idempotent consumer deduplication (`processed_events`), and `trace_headers` propagation.

## 3. STRIDE Threat Analysis
| Category | Threat Example | Mitigation Implemented | Residual / Planned |
|----------|----------------|------------------------|--------------------|
| **Spoofing** | Credential stuffing, MFA bypass, forged `X-Forwarded-For` | Argon2id + constant-time verify, `(email, IP)` progressive delay, TOTP + backup codes, Nginx `$remote_addr` overwrite | WebAuthn/passkeys |
| **Tampering** | Modifying posted ledger entries, transactions, or audit logs | Append-only DB triggers on `ledger_entries`, `audit_log`, `transactions`; SHA-256 audit hash chain | Least-privilege `finguard_app` DB role without `UPDATE`/`DELETE` |
| **Repudiation** | Disputed admin actions, deposits, or fraud overrides | Transactional `audit_log` with `actor_id`, `actor_role`, `before`/`after` JSONB, `request_id`, `trace_id`, chain verifier | External WORM archive export |
| **Information Disclosure** | User enumeration, secret leaks in OpenAPI/logs, unauth `/metrics` | Constant-time login check, `Cache-Control: no-store`, authenticated `/metrics`, PII redaction in logs & OTel spans | Column-level PII encryption & mTLS in data tier |
| **Denial of Service** | Lockout DoS, unpaginated queries, hot-row lock contention | Failure-only rate limiting, keyset cursor pagination, DB timeouts | PgBouncer & monthly `ledger_entries` partitioning |
| **Elevation of Privilege** | Self-promotion to `ADMIN`, stolen session enrolling MFA | Four-eyes approval for `ADMIN` promotion, password + fresh `auth_time` on `/auth/mfa/setup`, RBAC checks | Continuous privilege recertification |

## 4. FinTech Attack Scenarios & Risk Classification
Likelihood and Impact use a 3-level scale (`Low`, `Medium`, `High`). Overall Risk = `Critical`, `High`, `Medium`, or `Low`.

| ID | Attack Scenario | STRIDE | Affected Assets | Likelihood | Impact | Risk | Primary Controls |
|----|-----------------|--------|-----------------|------------|--------|------|------------------|
| **AT-01** | **Account takeover** (phishing, credential stuffing, stolen refresh token) | S | A-03, A-04, A-01 | Medium | High | **High** | Argon2id, progressive delay, TOTP MFA, refresh token rotation & reuse detection (`family_id` revocation), Redis `jti` revocation |
| **AT-02** | **IDOR & unauthorized account access** (reading/transferring another user's account ID) | I, E | A-01, A-02 | Medium | High | **High** | Server-side ownership & RBAC checks (`get_current_user` + permission checks), UUID identifiers, negative authorization tests |
| **AT-03** | **Transfer replay & duplicate financial operations** (resubmitting or racing transfers/refunds) | T, R | A-01, A-02 | High | High | **Critical** | `Idempotency-Key` uniqueness constraint (`uq_transactions_scope_key`), row-level locking, concurrency suite (`test_p2_concurrency_suite.py`) |
| **AT-04** | **Ledger manipulation** (altering/deleting posted entries or posting unbalanced entries) | T, R | A-02 | Low | High | **High** | Append-only `ledger_entries_immutable()` DB trigger, double-entry balance checks (`sum == 0`), nightly `reconcile_ledger.py`, audit hash chain |
| **AT-05** | **Privilege escalation** (CUSTOMER calling admin/monitoring endpoints or promoting self) | E | A-01, A-05 | Low | High | **High** | Server-side RBAC (`Permission.MONITORING_READ`), four-eyes maker-checker approvals, UI role gating, Playwright role E2E |
| **AT-06** | **Fraud detection bypass** (structuring amounts, evading ML or rule engine, tampering with model file) | T, E | A-05, A-01 | Medium | High | **High** | Dual rule + ML (`fraud_gradient_boosting.joblib`) scoring, SHA-256 model metadata integrity (`meta.json`), pinned `scikit-learn==1.10.0`, analyst alert workflow |
| **AT-07** | **Forged payment webhooks / external callbacks** | S, T | A-01, A-06 | Medium | High | **High** | HMAC signature validation + timestamp replay window + strict schema validation for any inbound webhook integration; reject unsigned callbacks |
| **AT-08** | **Unauthorized event publication / poisoned Redpanda messages** | S, T | A-06, A-01 | Low | High | **High** | Transactional outbox pattern (events created only inside committed DB tx), strict `validate_transfer_event` contract, idempotent `processed_events` deduplication, internal-only broker network |

## 5. Linked Security Requirements
| Req ID | Threat(s) | Requirement | Verification / Enforcement |
|--------|-----------|-------------|----------------------------|
| **SEC-01** | AT-01 | All auth tokens must rotate on refresh, revoke immediately on logout via Redis (fail-closed in prod), and never reside in `localStorage`. | `test_refresh_tokens.py`, `test_p2_token_revocation_fail_closed.py`, `finguard.spec.ts` |
| **SEC-02** | AT-02, AT-05 | Every non-public endpoint must require `get_current_user` and enforce resource ownership and role permissions server-side. | `test_rbac_permissions.py`, `test_p1_openapi_contract.py`, `finguard.spec.ts` |
| **SEC-03** | AT-03 | Financial mutations must require `Idempotency-Key`, lock involved accounts deterministically, and prevent overdrafts/double-refunds under concurrency. | `test_p2_concurrency_suite.py`, `test_phase1_money_integrity.py` |
| **SEC-04** | AT-04 | `ledger_entries` and `audit_log` must remain append-only and balanced (`debit + credit == 0`); reconciliation must run in CI and alert on imbalance. | `test_ledger_invariants.py`, `reconcile_ledger.py`, `LedgerReconciliationImbalance` alert |
| **SEC-05** | AT-06 | ML model artifacts must match pinned `scikit-learn` version and recorded SHA-256 digest; high-risk transfers must trigger review/block alerts. | `test_p2_fraud_real.py`, `fraud_gradient_boosting.meta.json`, `fraud-operations.json` |
| **SEC-06** | AT-07 | External payment callbacks must verify cryptographic signatures and reject stale timestamps or duplicate event IDs. | Security design gate + Semgrep/ZAP DAST checks |
| **SEC-07** | AT-08 | Consumers must validate event envelope schema/version (`validate_transfer_event`) and deduplicate via `processed_events` before side effects. | `test_event_streaming.py`, `test_outbox.py`, `test_p2_testcontainers_integration.py` |
| **SEC-08** | All | Telemetry, logs, and OpenAPI specs must never expose passwords, tokens, MFA secrets, or raw payment identifiers; containers run non-root. | `test_p3_tracing.py`, `test_p3_metrics.py`, `test_phase5_deployment_hardening.py`, Trivy & Semgrep CI |
