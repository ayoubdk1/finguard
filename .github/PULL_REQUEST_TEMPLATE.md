## Summary
- What changed and why:

## Security & Ledger Checklist
- [ ] Double-entry invariants preserved (balanced entries, no negative customer balances, integer minor units)
- [ ] Sensitive endpoints enforce RBAC permissions, ownership checks, and audit logging
- [ ] No secrets, fallback dev keys, or PII committed
- [ ] Database migrations are backwards-compatible and use `CONCURRENTLY` for large indexes where applicable

## Testing
- [ ] Backend checks passed (`ruff check app`, `mypy app`, `alembic upgrade head`, `pytest`)
- [ ] Frontend checks passed (`tsc -b --noEmit`, `npm run lint`, `npm test`, `npm run test:e2e`)

## Rollback Plan
- How to safely roll back this change (including `alembic downgrade -1` if a migration is included):
