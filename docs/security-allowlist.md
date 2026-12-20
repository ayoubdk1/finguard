# Security Scan Allowlist & Accepted Risks

All dependency, configuration, and container scanners (`pip-audit`, `npm audit --audit-level=high`, and `trivy`) run in `.github/workflows/ci.yml`.

## Trivy Severity Policy
- **CRITICAL & HIGH** (fixable): **Blocking** security gate (`exit-code: "1"`) for container images and filesystem dependencies.
- **MEDIUM & LOW**: Reported in CI output for triage and remediation planning (non-blocking).
- **Misconfigurations** (`scan-type: config`): Scans `backend/Dockerfile`, `frontend/Dockerfile`, `docker-compose.yml`, and `monitoring/`.
- **SBOMs**: CycloneDX JSON SBOMs (`backend-sbom.cdx.json`, `frontend-sbom.cdx.json`) are generated on every CI run and uploaded as the `trivy-sboms` artifact (plus release SBOMs in `.github/workflows/release-sbom.yml`).

## Exception Policy
Every entry added to `.trivyignore` **must** specify:
1. **Justification**: Why the CVE is non-exploitable or upstream-unfixed.
2. **Expiration Date**: Using Trivy's native `exp:YYYY-MM-DD` directive (maximum 90 days before mandatory re-review).
3. **Owner**: Team or maintainer responsible for removing the exception once patched.

## Accepted Risks
| Tool | Identifier | Package / Image | Owner | Justification | Expiration Date |
|------|-----------|-----------------|-------|---------------|-----------------|
| (none currently) | - | - | - | - | - |
