# FinGuard Onboarding with GitHub Codespaces

## 1. Contributor Journey
1. **Fork** `https://github.com/ayoubdk1/finguard`.
2. **Launch a Codespace**: click **Code -> Codespaces -> Create codespace on main** (4 CPUs / 8 GB RAM / 32 GB storage via `.devcontainer/devcontainer.json`).
3. **Automatic Setup**: `postCreateCommand` copies `.env.example` to `.env` (if missing) and installs backend (`requirements.lock`, `requirements-dev.txt`) and frontend (`npm ci`) dependencies.
4. **Start Services**: `docker compose up -d --build --wait && docker compose ps` (reuses existing `docker-compose.yml`).
5. **Run Tests**:
   - Backend: `cd backend && ruff check app && mypy app --config-file pyproject.toml && pytest -q --cov=app`
   - Frontend: `cd frontend && npx tsc -b --noEmit && npm run lint && npm test -- --run`
6. **Create a Branch**: `git checkout -b feat/my-first-change`
7. **Commit, Push & PR**: `git add <files> && git commit -m "feat: ..." && git push -u origin feat/my-first-change`, then click **Compare & pull request** on GitHub.

## 2. Environment Variables & Forwarded Ports
All defaults in `.env.example` are safe dev placeholders (no real credentials or production data).
- Env vars: `DATABASE_URL`, `FINGUARD_REDIS_URL`, `FINGUARD_JWT_SECRET`, `FINGUARD_ENV`, `PYTHONPATH`.
- Ports: `5173` (Vite), `8088` (Nginx), `8000` (FastAPI), `5433` (PostgreSQL), `6379` (Redis), `19092` (Redpanda), `9090` (Prometheus), `3000` (Grafana), `3200` (Tempo).

## 3. Costs & Local Alternative
- GitHub Free includes 120 core-hours/month and 15 GB storage (~30 hours/month on 4 CPUs). **Stop or delete idle Codespaces** and set an idle timeout to avoid charges.
- **Local alternative (no cloud quota)**: install Docker Desktop + VS Code **Dev Containers**, clone your fork, and select **Dev Containers: Reopen in Container**.
