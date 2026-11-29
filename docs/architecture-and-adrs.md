# FinGuard Architecture & ADRs

## System Architecture

```mermaid
flowchart LR
    Browser["Web Browser"] -->|":8088"| Nginx["Nginx Reverse Proxy"]
    Nginx -->|"/api/"| API["FastAPI Backend"]
    API --> PG["PostgreSQL 16"]
    API --> Redis["Redis 7"]
    API --> Worker["Outbox Publisher"]
    Worker --> Redpanda["Redpanda / Kafka"]
```

## Architecture Decision Records
- **ADR-001:** Double-entry append-only ledger in integer minor units with DB triggers.
- **ADR-002:** Sorted-UUID pessimistic locking on customer accounts only (lock-free SYSTEM_*).
- **ADR-003:** Transactional outbox with idempotent ProcessedEvent consumers.
- **ADR-004:** httpOnly SameSite refresh cookies and payload-bound SCA step-up tokens.
- **ADR-005:** Pre-settlement balance_holds deducted from available_balance_cents.
