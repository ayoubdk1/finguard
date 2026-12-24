# 0002 ? Double-Entry Ledger

- **Status:** Accepted
- **Date:** 2026-12-24

## Context & Engineering Problem
Updating a single mutable `balance` column loses transaction history, invites race conditions, and makes fraud/dispute reconciliation unreliable.

## Considered Alternatives
- **Mutable balance column only**: Simple, but no auditability or mathematical proof of balance integrity.
- **Single-entry transaction log**: Shows history, but fails to prove money was neither created nor destroyed across accounts.

## Chosen Solution
Record every financial movement as **append-only, balanced double-entry `ledger_entries`** (signed integer minor units `amount`, `<> 0`) paired with a materialized `account_balances` table.

## Technical Justification
Every transaction's entries sum to zero per currency, `ledger_entries_immutable()` blocks `UPDATE`/`DELETE`, and corrections occur exclusively through compensating reversal entries. Using integer minor units avoids floating-point rounding errors.

## Consequences & Trade-offs
- **Positive:** Full auditability, deterministic reconciliation, and tamper resistance.
- **Trade-off:** More write amplification and schema complexity than a single column; requires maintaining `account_balances` in the same DB transaction to avoid full-table sums on reads.
