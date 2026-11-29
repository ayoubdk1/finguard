import csv
import io
from datetime import date, datetime, timedelta, timezone
from typing import Any, Protocol
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Account,
    AccountType,
    BankStatementLine,
    Dispute,
    ExchangeRate,
    FXQuote,
    LedgerEntry,
    ReconciliationBreak,
    Transaction,
)
from app.services.fx import calculate_fx_conversion, get_latest_rate
from app.services.ledger import EntryInput, compute_request_hash, post_transaction

DISPUTE_REASONS = {"DUPLICATE", "FRAUD", "OPERATIONAL_ERROR", "CHARGEBACK"}


class RateProvider(Protocol):
    def get_rate(self, db: Session, base_currency: str, target_currency: str) -> ExchangeRate: ...


class DBRateProvider:
    def get_rate(self, db: Session, base_currency: str, target_currency: str) -> ExchangeRate:
        return get_latest_rate(db, base_currency, target_currency)


def create_fx_quote(
    db: Session,
    *,
    user_id: UUID,
    base_currency: str,
    target_currency: str,
    source_amount_cents: int,
    ttl_seconds: int = 30,
    provider: RateProvider | None = None,
) -> FXQuote:
    if source_amount_cents <= 0:
        raise HTTPException(status_code=422, detail="Amount must be positive")
    if base_currency == target_currency:
        raise HTTPException(status_code=400, detail="Currencies must differ for FX quote")
    rate_obj = (provider or DBRateProvider()).get_rate(db, base_currency, target_currency)
    converted, fee_cents, _eff = calculate_fx_conversion(
        source_amount_cents=source_amount_cents,
        base_currency=base_currency,
        target_currency=target_currency,
        rate_scaled=rate_obj.rate,
        fee_bps=rate_obj.fee_bps,
    )
    quote = FXQuote(
        user_id=user_id,
        base_currency=base_currency,
        target_currency=target_currency,
        rate_scaled=int(rate_obj.rate),
        fee_bps=int(rate_obj.fee_bps),
        source_amount_cents=source_amount_cents,
        converted_amount_cents=converted,
        fee_cents=fee_cents,
        expires_at=datetime.now(timezone.utc) + timedelta(seconds=ttl_seconds),
    )
    db.add(quote)
    db.flush()
    return quote


def compute_fx_exposure(db: Session, limit_cents: int = 10_000_000) -> dict[str, Any]:
    rows = db.execute(
        select(Account.currency, func.coalesce(func.sum(LedgerEntry.amount), 0))
        .outerjoin(LedgerEntry, LedgerEntry.account_id == Account.id)
        .where(Account.account_type == AccountType.SYSTEM, Account.name == "SYSTEM_FX")
        .group_by(Account.currency)
    ).all()
    positions = {ccy: int(bal or 0) for ccy, bal in rows}
    breaches = [ccy for ccy, bal in positions.items() if abs(bal) > limit_cents]
    return {"positions_cents": positions, "limit_cents": limit_cents, "breaches": breaches}


def open_dispute_with_provisional_credit(
    db: Session,
    *,
    transaction_id: UUID,
    opened_by: UUID,
    reason: str,
    deadline_days: int = 30,
) -> Dispute:
    if reason not in DISPUTE_REASONS:
        raise HTTPException(status_code=422, detail=f"Invalid dispute reason: {reason}")
    orig_tx = db.get(Transaction, transaction_id)
    if orig_tx is None:
        raise HTTPException(status_code=404, detail="Transaction not found")
    debit = next((e for e in orig_tx.entries if e.amount < 0), None)
    if debit is None:
        raise HTTPException(status_code=400, detail="Transaction has no debit entry to dispute")
    src_acct = db.get(Account, debit.account_id)
    if src_acct is None:
        raise HTTPException(status_code=404, detail="Source account not found")
    suspense = db.scalar(
        select(Account).where(Account.account_type == AccountType.SYSTEM, Account.name == "SYSTEM_DISPUTE_SUSPENSE", Account.currency == src_acct.currency)
    )
    if suspense is None:
        suspense = Account(name="SYSTEM_DISPUTE_SUSPENSE", account_type=AccountType.SYSTEM, currency=src_acct.currency)
        db.add(suspense)
        db.flush()
    amt = abs(int(debit.amount))
    prov_tx = post_transaction(
        session=db,
        idempotency_key=f"dispute-prov:{transaction_id}",
        idempotency_scope="system:dispute_provisional",
        request_hash=compute_request_hash({"transaction_id": str(transaction_id), "reason": reason}),
        entries=[EntryInput(suspense.id, -amt), EntryInput(src_acct.id, amt)],
        description=f"Provisional credit for dispute ({reason})",
        commit=False,
    )
    dispute = Dispute(
        transaction_id=transaction_id,
        opened_by=opened_by,
        reason=reason,
        status="PROVISIONAL_CREDIT",
        provisional_tx_id=prov_tx.id,
        deadline_at=datetime.now(timezone.utc) + timedelta(days=deadline_days),
    )
    db.add(dispute)
    db.flush()
    return dispute


def resolve_dispute(db: Session, *, dispute_id: UUID, outcome: str) -> Dispute:
    if outcome not in ("RESOLVED_WIN", "RESOLVED_LOSS"):
        raise HTTPException(status_code=422, detail="Outcome must be RESOLVED_WIN or RESOLVED_LOSS")
    dispute = db.scalar(select(Dispute).where(Dispute.id == dispute_id).with_for_update())
    if dispute is None:
        raise HTTPException(status_code=404, detail="Dispute not found")
    if dispute.status != "PROVISIONAL_CREDIT":
        raise HTTPException(status_code=409, detail=f"Dispute already {dispute.status}")
    if outcome == "RESOLVED_LOSS" and dispute.provisional_tx_id is not None:
        prov_tx = db.get(Transaction, dispute.provisional_tx_id)
        if prov_tx is not None:
            reverse_entries = [EntryInput(e.account_id, -int(e.amount)) for e in prov_tx.entries]
            post_transaction(
                session=db,
                idempotency_key=f"dispute-clawback:{dispute.id}",
                idempotency_scope="system:dispute_clawback",
                request_hash=compute_request_hash({"dispute_id": str(dispute.id), "outcome": outcome}),
                entries=reverse_entries,
                description="Clawback provisional credit on dispute loss",
                commit=False,
            )
    dispute.status = outcome
    dispute.resolved_at = datetime.now(timezone.utc)
    db.flush()
    return dispute


def import_bank_statement_csv(db: Session, csv_text: str) -> int:
    reader = csv.DictReader(io.StringIO(csv_text))
    imported = 0
    for row in reader:
        ref = row["external_ref"].strip()
        if db.scalar(select(BankStatementLine).where(BankStatementLine.external_ref == ref)) is not None:
            continue
        db.add(
            BankStatementLine(
                external_ref=ref,
                value_date=date.fromisoformat(row["value_date"].strip()),
                amount_cents=int(row["amount_cents"]),
                currency=row["currency"].strip().upper(),
                counterparty=row.get("counterparty", "").strip(),
            )
        )
        imported += 1
    db.flush()
    return imported


def match_bank_statements(db: Session) -> dict[str, int]:
    unmatched = list(db.scalars(select(BankStatementLine).where(BankStatementLine.matched_tx_id.is_(None))).all())
    matched_count = 0
    breaks_created = 0
    for line in unmatched:
        candidate = db.scalar(
            select(LedgerEntry.transaction_id).where(
                LedgerEntry.amount == line.amount_cents,
                LedgerEntry.currency == line.currency,
            ).limit(1)
        )
        if candidate is not None:
            line.matched_tx_id = candidate
            matched_count += 1
        else:
            existing_brk = db.scalar(
                select(ReconciliationBreak).where(ReconciliationBreak.statement_line_id == line.id)
            )
            if existing_brk is None:
                db.add(ReconciliationBreak(statement_line_id=line.id, break_type="UNMATCHED_BANK_LINE", status="OPEN"))
                breaks_created += 1
    db.flush()
    return {"matched": matched_count, "breaks_created": breaks_created}
