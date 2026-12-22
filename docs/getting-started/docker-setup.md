# Docker Setup

Start the full stack with `docker compose up -d --build` and verify with `docker compose ps`.

| Service | Port | Role |
| --- | --- | --- |
| `frontend` | `8088:8080` | React/Vite SPA on unprivileged Nginx |
| `backend` | `8000` (internal) | FastAPI API server (`uid 10001`) |
| `outbox-publisher` | internal | Transactional outbox worker to Redpanda |
| `db` | `5433:5432` | PostgreSQL 16.4 ledger database |
| `redis` | `6379:6379` | Token revocation & rate limiting |
| `redpanda` | `19092:19092` | Kafka-compatible event broker |
| `prometheus` | `9090:9090` | Metrics scraper |
| `grafana` | `3000` (internal) | Dashboards |
| `tempo` | `3200:3200` | Distributed tracing |

Stop with `docker compose down` (keep volumes) or `docker compose down -v` (reset all volumes).
