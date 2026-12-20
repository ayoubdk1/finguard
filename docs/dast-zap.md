# FinGuard Dynamic Application Security Testing (OWASP ZAP)

FinGuard runs automated **OWASP ZAP** authenticated API scans against a dedicated **staging** environment via `.github/workflows/zap-dast.yml`. Never run DAST against production.

## 1. Required GitHub Configuration
- **Repository Variable** `STAGING_BASE_URL`: Base URL of the isolated staging API (e.g., `https://staging-api.example.internal`).
- **Repository Secret** `ZAP_STAGING_BEARER_TOKEN`: Short-lived, non-admin staging JWT or service token used for authenticated OpenAPI scanning. Rotate regularly and revoke immediately after testing if compromised.

## 2. Coverage Mapped to OWASP API Security Top 10
| Category | How FinGuard Tests It |
|----------|-----------------------|
| API1: Broken Object Level Authorization (BOLA) | Authenticated Pytest RBAC suite + manual/DAST staging checks across two test accounts |
| API2: Broken Authentication | ZAP cookie/session checks (`10010`, `10011`, `10054`) + Pytest JWT/MFA/revocation tests |
| API3: Broken Object Property Level Authorization | OpenAPI contract tests (`test_p1_openapi_contract.py`) checking no secret fields leak |
| API4: Unrestricted Resource Consumption | Redis distributed rate-limiting tests (`test_distributed_rate_limit.py`) |
| API5: Broken Function Level Authorization | Role-restricted endpoint tests + Playwright `CUSTOMER` role gating E2E |
| API7: Server Side Request Forgery | Semgrep SAST + ZAP active scan rules |
| API8: Security Misconfiguration | ZAP header/error-disclosure rules (`10020`, `10021`, `10035`, `90022`) + Trivy config scan |
| API9: Improper Inventory Management | OpenAPI route coverage test (`test_p1_openapi_contract.py`) |
| API10: Unsafe Consumption of APIs | Strict schema validation + Semgrep deserialization rules |

## 3. False-Positive Classification & Remediation Process
1. Download the `zap-dast-report` artifact (`report_html.html`, `report_json.json`, `report_md.md`) from the workflow run.
2. Classify each alert as:
   - **Confirmed Finding**: Reproduce in staging, open a tracking issue, and remediate according to severity SLA (Critical: 48h, High: 7d, Medium: 30d, Low: 90d).
   - **False Positive / Accepted Risk**: Add an entry to `.zap/rules.tsv` (`IGNORE` or `WARN`) with owner, technical justification, and review date in the table below.

| Rule ID | Alert Name | Owner | Classification / Justification | Review Date |
|---------|-----------|-------|-------------------------------|-------------|
| (none currently) | - | - | - | - |

## 4. Release Gate Policy
- `fail_action: true` blocks the workflow on confirmed `FAIL` rules (injection, XSS, cookie security flags, and application error/stack-trace disclosure).
- Rotate `ZAP_STAGING_BEARER_TOKEN` and reset staging test data after scheduled scans.
