# Troubleshooting

## Container Logs & Health
- Inspect logs: `docker compose logs -f backend frontend outbox-publisher`
- Check status: `docker compose ps`

## Windows Application Control Blocks Native Binaries
Run tests in Linux containers instead of host `.venv`:
- Backend: `docker run --rm -v ${PWD}/backend:/app -w /app python:3.13-slim bash -c "pip install -q -r requirements.lock -r requirements-dev.txt && pytest"`
- Frontend: `docker run --rm -v ${PWD}/frontend:/frontend -w /frontend node:24-slim npm test -- --run`
