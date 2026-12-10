import hashlib
import json
import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Callable

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    Account,
    AccountBalance,
    AccountType,
    BalanceHold,
    GLAccount,
    LedgerEntry,
    Transaction,
    TransactionStatus,
)

logger = logging.getLogger(__name__)


class LedgerError(Exception):
    """Base error for ledger posting failures."""


class InvalidTransaction(LedgerError):
    """Raised when a transaction violates double-entry rules."""


class AccountNotFound(LedgerError):
    """Raised when one or more accounts do not exist."""


class InsufficientFunds(LedgerError):
    """Raised when a customer account would go below zero."""


class IdempotencyConflict(LedgerError):
    """Raised when an idempotency key is reused with a different request payload."""


@dataclass(frozen=True)
class EntryInput:
    account_id: uuid.UUID
    amount: int  # signed cents; negative = debit, positive = credit


def compute_request_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def get_system_account(session: Session, name: str, currency: str) -> Account:
    """Return the unique SYSTEM account for (name, currency) or raise AccountNotFound."""
    acct = session.scalar(
        select(Account).where(
            Account.account_type == AccountType.SYSTEM,
            Account.name == name,
            Account.currency == currency,
        )
    )
    if acct is None:
        raise AccountNotFound(f"{currency} {name} account not found")
    return acct


def get_balance(session: Session, account_id: uuid.UUID) -> int:
    """Rule I4: the balance is always derived from the ledger."""
    val = session.scalar(
        select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
            LedgerEntry.account_id == account_id
        )
    )
    return int(val or 0)


def get_active_holds_total(session: Session, account_id: uuid.UUID) -> int:
    now = datetime.now(timezone.utc)
    val = session.scalar(
        select(func.coalesce(func.sum(BalanceHold.amount_cents), 0)).where(
            BalanceHold.account_id == account_id,
            BalanceHold.status == "ACTIVE",
            (BalanceHold.expires_at.is_(None)) | (BalanceHold.expires_at > now),
        )
    )
    return int(val or 0)


def get_available_balance(session: Session, account_id: uuid.UUID) -> int:
    return get_balance(session, account_id) - get_active_holds_total(session, account_id)


def create_balance_hold(
    session: Session,
    *,
    account_id: uuid.UUID,
    amount_cents: int,
    currency: str,
    source_type: str,
    source_id: uuid.UUID | None = None,
    expires_at: datetime | None = None,
) -> BalanceHold:
    if amount_cents <= 0:
        raise InvalidTransaction("hold amount must be positive")
    acct = session.scalar(
        select(Account)
        .where(Account.id == account_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if acct is None:
        raise AccountNotFound(f"account {account_id} not found")
    if getattr(acct, "status", "ACTIVE") != "ACTIVE":
        raise InvalidTransaction(f"account {account_id} is {acct.status}")
    if acct.account_type == AccountType.CUSTOMER and get_available_balance(session, acct.id) < amount_cents:
        raise InsufficientFunds(f"insufficient available funds in account {acct.id}")
    hold = BalanceHold(
        account_id=acct.id,
        amount_cents=amount_cents,
        currency=currency,
        source_type=source_type,
        source_id=source_id,
        status="ACTIVE",
        expires_at=expires_at,
    )
    session.add(hold)
    session.flush()
    return hold



def _find_by_key(session: Session, key: str, scope: str = "global") -> Transaction | None:
    return session.scalar(
        select(Transaction).where(
            Transaction.idempotency_scope == scope,
            Transaction.idempotency_key == key,
        )
    )


def post_transaction(
    session: Session,
    idempotency_key: str,
    entries: list[EntryInput],
    description: str = "",
    before_commit: Callable[[Session, Transaction], Any] | None = None,
    *,
    idempotency_scope: str = "global",
    request_hash: str | None = None,
    original_transaction_id: uuid.UUID | None = None,
    capture_hold_id: uuid.UUID | None = None,
    commit: bool = True,
) -> Transaction:
    # 1. Validate the request itself (R1, R3, I1, I9)
    if not idempotency_key:
        raise InvalidTransaction("idempotency key is required")
    if len(entries) < 2:
        raise InvalidTransaction("a transaction needs at least 2 entries")

    for e in entries:
        if not isinstance(e.amount, int) or isinstance(e.amount, bool):
            raise InvalidTransaction("amounts must be integers in cents")
        if e.amount == 0:
            raise InvalidTransaction("amounts must be non-zero")

    if sum(e.amount for e in entries) != 0:
        raise InvalidTransaction("transaction is not balanced")

    # 2. Idempotency (I7): same (scope, key) returns the original transaction or raises on hash mismatch
    existing = _find_by_key(session, idempotency_key, scope=idempotency_scope)
    if existing is not None:
        if request_hash is not None and existing.request_hash is not None and existing.request_hash != request_hash:
            raise IdempotencyConflict("Idempotency key used for different request payload")
        return existing

    # 3. Load involved accounts; lock ONLY customer accounts in sorted UUID order
    # (SYSTEM_* accounts are exempt from overdraft and must not become hot-row lock bottlenecks)
    account_ids = sorted({e.account_id for e in entries})
    accounts = list(
        session.scalars(
            select(Account).where(Account.id.in_(account_ids)).order_by(Account.id)
        ).all()
    )

    if len(accounts) != len(account_ids):
        if commit:
            session.rollback()
        raise AccountNotFound("one or more accounts do not exist")

    customer_ids = sorted(a.id for a in accounts if a.account_type == AccountType.CUSTOMER)
    if customer_ids:
        locked_customers = list(
            session.scalars(
                select(Account)
                .where(Account.id.in_(customer_ids))
                .order_by(Account.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            ).all()
        )
        locked_map = {a.id: a for a in locked_customers}
        accounts = [locked_map.get(a.id, a) for a in accounts]

    by_id = {a.id: a for a in accounts}

    # 4. One currency per transaction (I2)
    if len({a.currency for a in accounts}) != 1:
        if commit:
            session.rollback()
        raise InvalidTransaction("transaction mixes currencies")

    # 5. No overdraft on customer accounts (I5)
    deltas: dict[uuid.UUID, int] = defaultdict(int)
    for e in entries:
        deltas[e.account_id] += e.amount

    if capture_hold_id is not None:
        hold = session.scalar(
            select(BalanceHold)
            .where(BalanceHold.id == capture_hold_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        if hold is None or hold.status != "ACTIVE":
            if commit:
                session.rollback()
            raise InvalidTransaction("balance hold is not active")
        hold.status = "CAPTURED"
        session.flush()

    for acct in accounts:
        acct_status = getattr(acct, "status", "ACTIVE")
        if acct_status == "CLOSED":
            if commit:
                session.rollback()
            raise InvalidTransaction(f"account {acct.id} is CLOSED")
        if acct_status == "FROZEN" and deltas[acct.id] < 0:
            if commit:
                session.rollback()
            raise InvalidTransaction(f"account {acct.id} is FROZEN and cannot be debited")
        if acct.account_type == AccountType.CUSTOMER and deltas[acct.id] < 0:
            if get_available_balance(session, acct.id) + deltas[acct.id] < 0:
                if commit:
                    session.rollback()
                raise InsufficientFunds(f"insufficient funds in account {acct.id}")

    # 6. Write ledger entries and outbox event atomically (I6)
    tx = Transaction(
        idempotency_key=idempotency_key,
        idempotency_scope=idempotency_scope,
        request_hash=request_hash,
        original_transaction_id=original_transaction_id,
        description=description,
        status=TransactionStatus.POSTED,
    )

    try:
        session.add(tx)
        session.flush()
        last_entry_by_acct: dict[uuid.UUID, int] = {}
        for e in entries:
            le = LedgerEntry(
                transaction_id=tx.id,
                account_id=e.account_id,
                amount=e.amount,
                currency=by_id[e.account_id].currency,
            )
            session.add(le)
            session.flush()
            last_entry_by_acct[e.account_id] = le.id
        for acct in accounts:
            if acct.account_type == AccountType.CUSTOMER:
                delta = deltas[acct.id]
                stmt = pg_insert(AccountBalance).values(
                    account_id=acct.id,
                    balance=delta,
                    last_entry_id=last_entry_by_acct.get(acct.id),
                ).on_conflict_do_update(
                    index_elements=["account_id"],
                    set_={
                        "balance": AccountBalance.balance + delta,
                        "last_entry_id": last_entry_by_acct.get(acct.id),
                        "updated_at": func.now(),
                    },
                )
                session.execute(stmt)
        session.flush()
        if before_commit is not None:
            before_commit(session, tx)
        if commit:
            session.commit()
    except IntegrityError as exc:
        if commit:
            session.rollback()
            winner = _find_by_key(session, idempotency_key, scope=idempotency_scope)
            if winner is not None:
                if request_hash is not None and winner.request_hash is not None and winner.request_hash != request_hash:
                    raise IdempotencyConflict("Idempotency key used for different request payload") from exc
                return winner
        raise LedgerError(str(exc.orig)) from exc
    except DBAPIError as exc:
        if commit:
            session.rollback()
        raise LedgerError(str(exc.orig)) from exc
    except Exception:
        logger.exception("Ledger posting failed")
        if commit:
            session.rollback()
        raise

    return tx


def verify_balance_projections(session: Session) -> list[dict[str, Any]]:
    """Compare every account_balances row against SUM(ledger_entries.amount)."""
    rows = session.execute(
        select(
            AccountBalance.account_id,
            AccountBalance.balance,
            func.coalesce(func.sum(LedgerEntry.amount), 0).label("ledger_sum"),
        )
        .outerjoin(LedgerEntry, LedgerEntry.account_id == AccountBalance.account_id)
        .group_by(AccountBalance.account_id, AccountBalance.balance)
    ).all()
    mismatches: list[dict[str, Any]] = []
    for account_id, proj_bal, ledger_sum in rows:
        if int(proj_bal) != int(ledger_sum):
            mismatches.append(
                {
                    "account_id": str(account_id),
                    "projected_balance": int(proj_bal),
                    "ledger_sum": int(ledger_sum),
                }
            )
    return mismatches


def _infer_gl_type(acct_type: AccountType, acct_name: str, gl_type: str | None) -> str:
    if gl_type:
        return gl_type
    if acct_type == AccountType.CUSTOMER:
        return "LIABILITY"
    if acct_name == "SYSTEM_FX_FEE_REVENUE":
        return "INCOME"
    return "ASSET"


def compute_trial_balance(session: Session) -> dict[str, dict[str, Any]]:
    """Compute per-currency trial balance asserting assets == liabilities + equity + (income - expense)."""
    rows = session.execute(
        select(
            LedgerEntry.currency,
            Account.account_type,
            Account.name,
            GLAccount.type,
            func.coalesce(func.sum(LedgerEntry.amount), 0),
        )
        .join(Account, Account.id == LedgerEntry.account_id)
        .outerjoin(GLAccount, GLAccount.code == Account.gl_code)
        .group_by(LedgerEntry.currency, Account.account_type, Account.name, GLAccount.type)
    ).all()

    by_ccy: dict[str, dict[str, int]] = defaultdict(
        lambda: {"ASSET": 0, "LIABILITY": 0, "EQUITY": 0, "INCOME": 0, "EXPENSE": 0}
    )
    for ccy, acct_type, acct_name, gl_type, total in rows:
        bucket = _infer_gl_type(acct_type, acct_name, gl_type)
        amt = int(total or 0)
        if bucket in ("ASSET", "EXPENSE"):
            by_ccy[ccy][bucket] += -amt
        else:
            by_ccy[ccy][bucket] += amt

    report: dict[str, dict[str, Any]] = {}
    for ccy, totals in by_ccy.items():
        lhs = totals["ASSET"]
        rhs = totals["LIABILITY"] + totals["EQUITY"] + (totals["INCOME"] - totals["EXPENSE"])
        report[ccy] = {
            **totals,
            "balanced": lhs == rhs,
            "difference": lhs - rhs,
        }
    return report
