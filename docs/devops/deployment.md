# Deployment

FinGuard ships hardened multi-stage container images:

- **Backend**: `python:3.13-slim-bookworm`, locked deps from `requirements.lock`, runs as non-root `appuser` (`uid 10001`), dev/packaging tools stripped.
- **Frontend**: `nginxinc/nginx-unprivileged:alpine-slim`, runs as `nginx` (`uid 101`), listens on `8080`.
- **GHCR Publishing**: Triggered automatically on `main`/`v*` tags after all CI checks succeed.

Ensure production `.env` secrets are managed outside Git and TLS terminates at the reverse proxy.
