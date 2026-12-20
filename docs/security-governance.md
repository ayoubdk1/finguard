# FinGuard Security Policies & Governance

## 1. Dependency Vulnerability & Patch-Management Policy
- **Pinned runtime locks**: Backend runtime images install strictly from `backend/requirements.lock` (no dev tools in production). Frontend installs strictly via `npm ci` against `frontend/package-lock.json`.
- **Automated blocking gates**:
  - `pip-audit -r backend/requirements.lock` (blocking on known advisories).
  - `npm audit --audit-level=high` (blocking on High/Critical advisories).
  - Trivy container & filesystem scans (blocking on fixable `CRITICAL,HIGH`; `MEDIUM,LOW` reported for triage).
- **Patch SLAs**: Critical <= 48h, High <= 7d, Medium <= 30d, Low <= 90d.
- **Exceptions**: Any temporary waiver in `.trivyignore` or `.zap/rules.tsv` must record an owner, justification, and expiration date (`exp:YYYY-MM-DD`, max 90 days) in `docs/security-allowlist.md` or `docs/dast-zap.md`.

## 2. Secure Coding Standards
- **Financial precision**: Represent all monetary values as integer minor units (`amount`, `amount_cents`, e.g., millimes for `TND`). Never use floating-point math for ledger balances.
- **Append-only ledger**: Never update or delete `ledger_entries` or `audit_log` rows; enforce balanced double-entry postings (`sum == 0`) inside atomic DB transactions.
- **SQL & input safety**: Use parameterized SQLAlchemy queries only (never f-strings inside `text()`). Validate all request payloads via Pydantic schemas and enforce `Idempotency-Key` on financial mutations.
- **Static enforcement**: Every PR must pass `ruff check app`, `mypy app`, `eslint`, `tsc -b --noEmit`, and Semgrep (`.semgrep/finguard-rules.yml` + `p/python`, `p/fastapi`, `p/jwt`, `p/owasp-top-ten`).

## 3. Secret-Management Policy
- Never commit `.env` files, private keys (`*.pem`, `*.key`), JWT secrets, MFA encryption keys, or tokens. Only `.env.example` with non-sensitive placeholders is tracked.
- `.dockerignore` files exclude `.env*`, keys, dev caches, and tests from container build contexts.
- Gitleaks scans every push and pull request in CI.
- In production, inject all secrets (`FINGUARD_JWT_SECRET`, `FINGUARD_MFA_ENCRYPTION_KEY`, `DATABASE_URL`, `REDIS_PASSWORD`, `GRAFANA_ADMIN_PASSWORD`) via a secret manager or CI/CD encrypted secrets?never bake them into Docker images or build args.

## 4. Authentication & Authorization Requirements
- **Passwords**: Hash with Argon2id (`pwdlib`); verify in constant time to prevent user enumeration.
- **MFA**: TOTP MFA + Argon2id backup codes; require recent `auth_time` and password verification on `/auth/mfa/setup`.
- **Tokens**: Keep short-lived access JWTs strictly in SPA memory (`frontend/src/services/api.ts`), never `localStorage`. Store refresh tokens in `httpOnly; SameSite=Strict` cookies (`Secure` in production) with single-use rotation and `family_id` reuse detection.
- **Revocation**: Revoke access token `jti`s in Redis on logout; fail closed (`HTTP 503`) in production or when `FINGUARD_REDIS_URL` is configured.
- **Authorization**: Enforce `get_current_user`, resource ownership, and RBAC permissions server-side on every non-public endpoint. Require four-eyes maker-checker approval for `ADMIN` promotions and manual deposits.

## 5. Data Protection & Logging-Redaction Rules
- Never log or emit in telemetry/traces: passwords, `mfa_secret`, `totp_secret`, access/refresh tokens, `Authorization` headers, cookies, `iban`, card numbers, emails, or SSNs (`sanitize_span_attributes` in `backend/app/core/tracing.py`).
- Prometheus labels must remain strictly low-cardinality (never `user_id`, `account_id`, `transaction_id`, `email`, or `token`, enforced by `tests/test_p3_metrics.py`).
- Sensitive API responses must set `Cache-Control: no-store`.
- OpenAPI schemas must never expose internal secret fields (verified by `tests/test_p1_openapi_contract.py`).

## 6. Security Review Requirements for Sensitive Changes
Mandatory peer/security review and full green CI are required for PRs touching:
- Authentication, sessions, MFA, RBAC, or token handling (`backend/app/security/`, `backend/app/routers/auth.py`).
- Ledger, transfers, refunds, FX, or DB migrations (`backend/app/services/ledger.py`, `backend/app/routers/transfers.py`, `backend/alembic/`).
- Fraud rules or ML model artifacts (`backend/app/services/ml_risk.py`, `backend/models/`).
- CI/CD workflows, Dockerfiles, Compose configs, or security policies (`.github/workflows/`, `Dockerfile`, `docker-compose.yml`, `.semgrep/`, `.zap/`, `.trivyignore`).

## 7. Incident Response & Credential-Rotation Procedures

### Incident Response Steps
1. **Contain**: Disable affected accounts, revoke active sessions (`revoke_all_user_sessions`), block offending IPs/tokens at Nginx/Redis, and pause outbox publishing if event tampering is suspected.
2. **Assess**: Use `X-Request-ID`, `X-Trace-Id` (Grafana Tempo), `audit_log` hash-chain verification, and `reconcile_ledger.py` to determine scope and confirm ledger integrity.
3. **Remediate**: Patch root cause, deploy verified container image (pinned SHA tag), and confirm all alerts clear (`High5xxRate`, `OutboxDeadEvents`, `LedgerReconciliationImbalance`).
4. **Post-Incident Review**: Document timeline, root cause, affected assets, and preventive regression tests within 5 business days.

### Credential-Rotation Runbook
| Credential | Procedure |
|------------|-----------|
| `FINGUARD_JWT_SECRET` | Generate a new >= 32-byte random secret in the secret manager, deploy backend, invalidate active sessions (forces clean re-authentication), confirm `/health` and `/auth/login` succeed. |
| `FINGUARD_MFA_ENCRYPTION_KEY` | Re-encrypt stored MFA seeds in a controlled maintenance migration with the new key before retiring the old key. |
| `POSTGRES_PASSWORD` | Create/update DB user password, update secret manager, rolling-restart `backend` and `outbox-publisher`, confirm `/health/ready` reports `db: ok`. |
| `REDIS_PASSWORD` | Update Redis config and secret manager simultaneously, restart `redis` and `backend`, confirm token revocation and rate limiting operate normally. |
| `ZAP_STAGING_BEARER_TOKEN` | Mint a fresh short-lived non-admin staging token, update GitHub secret, revoke the previous token immediately. |
| `GRAFANA_ADMIN_PASSWORD` | Rotate in Grafana & secret manager, verify admin login on internal network only. |
