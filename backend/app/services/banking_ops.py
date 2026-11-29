import secrets
from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import (
    Account,
    AccountBalanceSnapshot,
    AccountType,
    Beneficiary,
    BusinessCalendar,
    EodRun,
    FeeSchedule,
    LedgerEntry,
    ScheduledTransfer,
)
from app.services.ledger import (
    EntryInput,
    InsufficientFunds,
    compute_request_hash,
    compute_trial_balance,
    post_transaction,
)

CUTOFF_HOUR_UTC = 16


def _iban_to_int(iban: str) -> int:
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(ord(ch) - 55) if ch.isalpha() else ch for ch in rearranged)
    return int(digits)


def generate_tunisian_iban(bban: str | None = None) -> str:
    """Generate a valid 24-char Tunisian IBAN (TN59...) with ISO 7064 mod-97 check digits."""
    body = bban or f"04018{secrets.randbelow(10**15):015d}"
    if len(body) != 20 or not body.isdigit():
        raise ValueError("Tunisian BBAN must be exactly 20 digits")
    check = 98 - (_iban_to_int(f"TN00{body}") % 97)
    return f"TN{check:02d}{body}"


def validate_iban(iban: str) -> bool:
    clean = iban.replace(" ", "").upper()
    if len(clean) < 15 or len(clean) > 34 or not clean[:2].isalpha() or not clean[2:4].isdigit():
        return False
    return _iban_to_int(clean) % 97 == 1


def compute_value_date(db: Session, now_utc: datetime | None = None) -> date:
    """Return current business date, rolling to next business day after 16:00 UTC or on weekends/holidays."""
    ts = now_utc or datetime.now(timezone.utc)
    candidate = ts.date()
    if ts.hour >= CUTOFF_HOUR_UTC:
        candidate += timedelta(days=1)
    for _ in range(14):
        if candidate.weekday() >= 5:
            candidate += timedelta(days=1)
            continue
        cal = db.get(BusinessCalendar, candidate)
        if cal is not None and not cal.is_business_day:
            candidate += timedelta(days=1)
            continue
        return candidate
    return candidate


def run_eod_snapshot(db: Session, business_date: date) -> EodRun:
    """Run EOD trial balance verification and write account_balance_snapshots."""
    report = compute_trial_balance(db)
    tb_ok = all(item["balanced"] for item in report.values())

    rows = db.execute(
        select(Account.id, func.coalesce(func.sum(LedgerEntry.amount), 0))
        .outerjoin(LedgerEntry, LedgerEntry.account_id == Account.id)
        .where(Account.account_type == AccountType.CUSTOMER)
        .group_by(Account.id)
    ).all()

    for acct_id, bal in rows:
        stmt = pg_insert(AccountBalanceSnapshot).values(
            account_id=acct_id,
            business_date=business_date,
            balance_cents=int(bal or 0),
        ).on_conflict_do_update(
            index_elements=["account_id", "business_date"],
            set_={"balance_cents": int(bal or 0)},
        )
        db.execute(stmt)

    run = db.get(EodRun, business_date)
    if run is None:
        run = EodRun(
            business_date=business_date,
            status="COMPLETED" if tb_ok else "FAILED",
            trial_balance_ok=tb_ok,
            snapshots_written=len(rows),
        )
        db.add(run)
    else:
        run.status = "COMPLETED" if tb_ok else "FAILED"
        run.trial_balance_ok = tb_ok
        run.snapshots_written = len(rows)
    db.flush()
    return run


def calculate_scheduled_fee(db: Session, *, product: str, customer_tier: str, amount_cents: int) -> int:
    now = datetime.now(timezone.utc)
    sched = db.scalar(
        select(FeeSchedule)
        .where(
            FeeSchedule.product == product,
            FeeSchedule.customer_tier == customer_tier,
            FeeSchedule.valid_from <= now,
            (FeeSchedule.valid_to.is_(None)) | (FeeSchedule.valid_to > now),
        )
        .order_by(FeeSchedule.valid_from.desc())
        .limit(1)
    )
    if sched is None:
        return 0
    fee = int(sched.flat_cents) + (amount_cents * int(sched.bps)) // 10_000
    fee = max(fee, int(sched.min_cents))
    if sched.max_cents is not None:
        fee = min(fee, int(sched.max_cents))
    return fee


def register_beneficiary(
    db: Session,
    *,
    owner_user_id: UUID,
    account_number: str,
    name: str,
    cooling_off_hours: int = 24,
) -> Beneficiary:
    clean_iban = account_number.replace(" ", "").upper()
    if not validate_iban(clean_iban):
        raise HTTPException(status_code=422, detail="Invalid IBAN check digits")
    existing = db.scalar(
        select(Beneficiary).where(
            Beneficiary.owner_user_id == owner_user_id,
            Beneficiary.account_number == clean_iban,
        )
    )
    if existing is not None:
        raise HTTPException(status_code=409, detail="Beneficiary already registered")
    now = datetime.now(timezone.utc)
    ben = Beneficiary(
        owner_user_id=owner_user_id,
        account_number=clean_iban,
        name=name.strip(),
        verified_at=now,
        cooling_off_until=now + timedelta(hours=cooling_off_hours),
    )
    db.add(ben)
    db.flush()
    return ben


def execute_due_scheduled_transfers(db: Session, run_date: date | None = None) -> dict[str, int]:
    today = run_date or date.today()
    due = list(
        db.scalars(
            select(ScheduledTransfer)
            .where(ScheduledTransfer.status == "SCHEDULED", ScheduledTransfer.schedule_date <= today)
            .with_for_update(skip_locked=True)
        ).all()
    )
    executed = 0
    failed = 0
    for sched in due:
        idem_key = f"sched:{sched.id}:{sched.schedule_date.isoformat()}"
        try:
            tx = post_transaction(
                session=db,
                idempotency_key=idem_key,
                idempotency_scope="system:scheduled_transfer",
                request_hash=compute_request_hash({"scheduled_id": str(sched.id), "amount_cents": sched.amount_cents}),
                entries=[
                    EntryInput(sched.source_account_id, -sched.amount_cents),
                    EntryInput(sched.destination_account_id, sched.amount_cents),
                ],
                description=sched.description or "Scheduled transfer",
                commit=False,
            )
            sched.status = "EXECUTED"
            sched.executed_tx_id = tx.id
            executed += 1
        except InsufficientFunds:
            sched.status = "FAILED"
            failed += 1
    db.flush()
    return {"executed": executed, "failed": failed}
