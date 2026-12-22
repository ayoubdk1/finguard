# CI/CD Pipeline

GitHub Actions runs `.github/workflows/ci.yml`, `.github/workflows/semgrep.yml`, `.github/workflows/zap-dast.yml`, and `.github/workflows/docs.yml`:

- **Backend**: `ruff`, `mypy`, `alembic upgrade head`, `pip-audit`, and `pytest` with `--cov-fail-under=90`.
- **Integration & E2E**: `testcontainers-tests` and Playwright `frontend-e2e`.
- **Security**: Trivy (fs/config + CycloneDX SBOMs), Semgrep SAST, and OWASP ZAP DAST.
- **Frontend**: `tsc`, `eslint`, `vitest`, and `npm audit --audit-level=high`.
- **Images**: `publish-ghcr` pushes SHA/semver-tagged images to GHCR on `main`/`v*` tags after CI passes.
