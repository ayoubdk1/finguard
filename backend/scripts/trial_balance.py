"""Daily trial balance verifier asserting assets == liabilities + equity + (income - expense) per currency."""

import json
import sys

from app.db.session import SessionLocal
from app.services.ledger import compute_trial_balance


def main() -> int:
    with SessionLocal() as db:
        report = compute_trial_balance(db)
    print(json.dumps(report, indent=2, sort_keys=True))
    unbalanced = {k: v for k, v in report.items() if not v["balanced"]}
    if unbalanced:
        print(f"TRIAL BALANCE MISMATCH: {unbalanced}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
