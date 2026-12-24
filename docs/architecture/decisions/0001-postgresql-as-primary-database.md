# 0001 ? PostgreSQL as Primary Database

- **Status:** Accepted
- **Date:** 2026-12-24

## Context & Engineering Problem
FinGuard is a core banking platform that must enforce strict financial correctness, atomic multi-row transfers, referential integrity across accounts/currencies, and tamper-resistant audit trails.

## Considered Alternatives
- **MongoDB / NoSQL**: Flexible schemas, but weaker multi-document relational constraints and harder to enforce strict ledger/FK invariants.
- **MySQL**: Solid ACID support, but less expressive check constraints, triggers, JSONB indexing, and partial unique indexes.
- **SQLite**: Zero-ops for demos, but unsuitable for concurrent production writes and row-level locking.

## Chosen Solution
Use **PostgreSQL 16** managed via SQLAlchemy and Alembic migrations as the single source of truth.

## Technical Justification
PostgreSQL provides ACID transactions, row-level locking, composite foreign keys (`accounts(id, currency)`), CHECK constraints (`ck_accounts_user_matches_type`, `amount <> 0`), PL/pgSQL immutability triggers (`ledger_entries_immutable()`), and native `JSONB` for audit snapshots.

## Consequences & Trade-offs
- **Positive:** Strong database-enforced invariants reduce bug blast radius.
- **Trade-off:** Requires connection pooling (e.g., PgBouncer at scale), careful online migrations (`CONCURRENTLY`), and planned partitioning for large `ledger_entries` tables.
