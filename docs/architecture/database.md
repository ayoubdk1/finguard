# Database Schema & Invariants

Core tables in PostgreSQL (managed via Alembic):

- **accounts**: `CUSTOMER` and `SYSTEM` types (`ck_accounts_user_matches_type`), status (`ACTIVE`, `FROZEN`, `CLOSED`, `DORMANT`), composite `(id, currency)` key.
- **transactions**: `id`, `idempotency_key`, `idempotency_scope`, `request_hash`, `idempotency_expires_at`, `original_transaction_id`, `description`, `status` (`PENDING`, `POSTED`, `FAILED`).
- **ledger_entries**: Append-only signed `amount` (`<> 0`), `currency`, protected by the `ledger_entries_immutable()` trigger (no `UPDATE`/`DELETE`).
- **account_balances**: Materialized balance cache (`balance`, `last_entry_id`, `updated_at`).
- **outbox_events**: Transactional outbox (`aggregate_id`, `correlation_id`, `status`: `PENDING`, `PUBLISHED`, `DEAD`).
- **audit_log**: Append-only SHA-256 hash-chained audit trail.

See [Ledger Rules](../ledger-rules.md) for full accounting invariants.
