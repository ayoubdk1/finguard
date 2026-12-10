import base64
import csv
import io
import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from app.db.models import (
    Account,
    AccountType,
    FraudAlert,
    FraudAlertStatus,
    LedgerEntry,
    Notification,
    Transaction,
    User,
)
from app.db.session import SessionLocal
from app.schemas.account import AccountCreate, AccountResponse, AccountStatusUpdate
from app.schemas.balance import BalanceResponse
from app.schemas.history import TransactionHistoryItem, TransactionHistoryResponse
from app.schemas.user import UserCreate, UserResponse
from app.security.dependencies import ensure_user_owns_account_id, get_current_user
from app.security.permissions import Permission, has_permission
from app.services.audit import get_client_ip, get_request_id, record_audit_event
from app.services.banking_ops import generate_tunisian_iban
from app.services.ledger import (
    get_active_holds_total,
    get_balance,
)

logger = logging.getLogger("finguard.security")

router = APIRouter()



@router.post("/users", response_model=UserResponse, status_code=201)
def create_user(
    data: UserCreate,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:

        user = User(
            email=data.email,
            full_name=data.full_name,
        )

        db.add(user)

        try:
            db.commit()

        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=409,
                detail="Email already registered",
            ) from exc

        db.refresh(user)
        return user


@router.post("/accounts", response_model=AccountResponse, status_code=201)
def create_account(
    data: AccountCreate,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(
        current_user.role, Permission.ACCOUNT_CREATE_OWN
    ):
        raise HTTPException(
            status_code=403,
            detail="Insufficient permissions",
        )
    if (
        not has_permission(
            current_user.role, Permission.ACCOUNT_CREATE_ANY
        )
        and data.user_id != current_user.id
    ):
        raise HTTPException(
            status_code=403,
            detail="Cannot create account for another user",
        )

    with SessionLocal() as db:

        user = db.get(User, data.user_id)

        if user is None:
            raise HTTPException(
                status_code=404,
                detail="User not found",
            )

        account = Account(
            user_id=data.user_id,
            name=data.name,
            account_type=AccountType.CUSTOMER,
            currency=data.currency,
            account_number=generate_tunisian_iban(),
        )

        db.add(account)
        db.commit()
        db.refresh(account)

        return account


@router.get("/accounts", response_model=list[AccountResponse])
def list_accounts(
    current_user: User = Depends(get_current_user),
):
    with SessionLocal() as db:

        query = select(Account).where(
            Account.account_type == AccountType.CUSTOMER
        )

        # Regular users can only see their own accounts.
        # Administrators can see all customer accounts.
        if not has_permission(
            current_user.role, Permission.ACCOUNT_READ_ALL
        ):
            query = query.where(
                Account.user_id == current_user.id
            )

        accounts = db.scalars(
            query.order_by(Account.created_at.desc())
        ).all()

        return accounts


@router.get(
    "/accounts/{account_id}/balance",
    response_model=BalanceResponse,
)
def account_balance(
    account_id: UUID,
    current_user: User = Depends(get_current_user),
):
    ensure_user_owns_account_id(account_id, current_user)

    with SessionLocal() as db:

        # 1. Find account
        account = db.get(Account, account_id)

        if account is None:
            raise HTTPException(
                status_code=404,
                detail="Account not found",
            )

        ledger_bal = get_balance(db, account.id)
        holds_total = get_active_holds_total(db, account.id)
        avail_bal = ledger_bal - holds_total

        return BalanceResponse(
            account_id=account.id,
            currency=account.currency,
            balance_cents=avail_bal,
            ledger_balance_cents=ledger_bal,
            available_balance_cents=avail_bal,
            holds_total_cents=holds_total,
        )


@router.get(
    "/accounts/{account_id}/transactions",
    response_model=TransactionHistoryResponse,
)
def account_transactions(
    account_id: UUID,
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
):
    ensure_user_owns_account_id(account_id, current_user)

    with SessionLocal() as db:
        account = db.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")

        q = (
            select(LedgerEntry, Transaction)
            .join(Transaction, LedgerEntry.transaction_id == Transaction.id)
            .where(LedgerEntry.account_id == account_id)
        )
        if cursor:
            try:
                raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
                ts_str, eid_str = raw.split("|", 1)
                c_ts = datetime.fromisoformat(ts_str)
                c_id = int(eid_str)
            except (ValueError, TypeError) as exc:
                logger.warning("Invalid pagination cursor: %s", exc)
                raise HTTPException(status_code=400, detail="Invalid pagination cursor") from exc
            q = q.where(
                or_(
                    Transaction.created_at < c_ts,
                    (Transaction.created_at == c_ts) & (LedgerEntry.id < c_id),
                )
            )
        else:
            q = q.offset(offset)

        rows = db.execute(
            q.order_by(Transaction.created_at.desc(), LedgerEntry.id.desc()).limit(limit + 1)
        ).all()

        has_more = len(rows) > limit
        page_rows = rows[:limit]
        next_cursor: str | None = None
        if has_more and page_rows:
            last_entry, last_tx = page_rows[-1]
            token = f"{last_tx.created_at.isoformat()}|{last_entry.id}"
            next_cursor = base64.urlsafe_b64encode(token.encode("utf-8")).decode("ascii")

        history = [
            TransactionHistoryItem(
                transaction_id=tx.id,
                created_at=tx.created_at,
                description=tx.description,
                status=tx.status.value,
                amount_cents=entry.amount,
                currency=entry.currency,
            )
            for entry, tx in page_rows
        ]
        return TransactionHistoryResponse(
            account_id=account_id,
            transactions=history,
            next_cursor=next_cursor,
        )


@router.get("/accounts/{account_id}/statement")
def account_statement(
    account_id: UUID,
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    format: str = Query(default="json", pattern="^(json|csv)$"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
):
    ensure_user_owns_account_id(account_id, current_user)
    with SessionLocal() as db:
        account = db.get(Account, account_id)
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")

        opening_balance = 0
        if from_date is not None:
            opening_balance = int(
                db.scalar(
                    select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                        LedgerEntry.account_id == account_id,
                        LedgerEntry.created_at < from_date,
                    )
                ) or 0
            )

        filters = [LedgerEntry.account_id == account_id]
        if from_date is not None:
            filters.append(LedgerEntry.created_at >= from_date)
        if to_date is not None:
            filters.append(LedgerEntry.created_at <= to_date)

        total_entries = int(db.scalar(select(func.count()).select_from(LedgerEntry).where(*filters)) or 0)
        period_sum = int(db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(*filters)) or 0)
        prior_sum = 0
        if offset > 0:
            sub = select(LedgerEntry.amount).where(*filters).order_by(LedgerEntry.created_at.asc(), LedgerEntry.id.asc()).limit(offset).subquery()
            prior_sum = int(db.scalar(select(func.coalesce(func.sum(sub.c.amount), 0))) or 0)

        rows = db.execute(
            select(LedgerEntry, Transaction)
            .join(Transaction, Transaction.id == LedgerEntry.transaction_id)
            .where(*filters)
            .order_by(LedgerEntry.created_at.asc(), LedgerEntry.id.asc())
            .limit(limit)
            .offset(offset)
        ).all()

        running = opening_balance + prior_sum
        entries = []
        for entry, tx in rows:
            running += int(entry.amount)
            entries.append({
                "entry_id": str(entry.id),
                "transaction_id": str(tx.id),
                "description": tx.description,
                "amount_cents": int(entry.amount),
                "currency": entry.currency,
                "running_balance_cents": running,
                "created_at": entry.created_at.isoformat(),
            })

        closing_balance = opening_balance + period_sum
        if format == "csv":
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(["entry_id", "transaction_id", "created_at", "description", "amount_cents", "currency", "running_balance_cents"])
            for item in entries:
                writer.writerow([
                    item["entry_id"],
                    item["transaction_id"],
                    item["created_at"],
                    item["description"],
                    item["amount_cents"],
                    item["currency"],
                    item["running_balance_cents"],
                ])
            return Response(
                content=buf.getvalue(),
                media_type="text/csv",
                headers={
                    "Content-Disposition": f'attachment; filename="statement-{account.id}.csv"',
                    "X-Opening-Balance-Cents": str(opening_balance),
                    "X-Closing-Balance-Cents": str(closing_balance),
                },
            )
        return {
            "account_id": str(account_id),
            "currency": account.currency,
            "opening_balance_cents": opening_balance,
            "closing_balance_cents": closing_balance,
            "derived_balance_check": True,
            "limit": limit,
            "offset": offset,
            "total_entries": total_entries,
            "entries": entries,
        }


@router.patch("/accounts/{account_id}/status", response_model=AccountResponse)
def update_account_status(
    account_id: UUID,
    payload: AccountStatusUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not (
        has_permission(current_user.role, Permission.USER_MANAGE)
        or has_permission(current_user.role, Permission.FRAUD_ALERT_RESOLVE)
    ):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as db:
        account = db.scalar(select(Account).where(Account.id == account_id).with_for_update())
        if account is None:
            raise HTTPException(status_code=404, detail="Account not found")
        if account.account_type != AccountType.CUSTOMER:
            raise HTTPException(status_code=400, detail="Cannot change status of system accounts")
        if account.status == "CLOSED" and payload.status != "CLOSED":
            raise HTTPException(status_code=409, detail="Closed accounts cannot be reopened")
        if payload.status == "CLOSED":
            raise HTTPException(
                status_code=409,
                detail="Closing an account requires four-eyes approval via /admin/change-requests (ACCOUNT_STATUS)",
            )
        if account.status == "FROZEN" and payload.status == "ACTIVE":
            raise HTTPException(
                status_code=409,
                detail="Unfreezing an account requires four-eyes approval via /admin/change-requests (ACCOUNT_STATUS)",
            )
        clean_reason = (payload.reason or "").strip()
        if payload.status == "FROZEN" and len(clean_reason) < 3:
            raise HTTPException(
                status_code=422,
                detail="A reason (min 3 characters) is required for emergency account freeze",
            )

        old_status = account.status
        account.status = payload.status
        account.status_reason = clean_reason or payload.reason
        account.status_changed_by = current_user.id
        account.status_changed_at = datetime.now(timezone.utc)
        if payload.status == "FROZEN":
            db.add(
                FraudAlert(
                    transaction_id=None,
                    account_id=account.id,
                    risk_score=1000,
                    reasons=["EMERGENCY_ACCOUNT_FREEZE"],
                    status=FraudAlertStatus.PENDING.value,
                    analyst_id=current_user.id if db.get(User, current_user.id) is not None else None,
                    analyst_notes=f"Emergency freeze by {current_user.email}: {clean_reason}",
                )
            )
        record_audit_event(
            db,
            action=f"ACCOUNT_STATUS_{payload.status}",
            resource_type="ACCOUNT",
            resource_id=account.id,
            actor_id=current_user.id,
            actor_role=current_user.role,
            ip_address=get_client_ip(request),
            request_id=get_request_id(request),
            before={"status": old_status},
            after={"status": payload.status, "reason": clean_reason or None},
        )
        db.commit()
        db.refresh(account)
        return account


@router.get("/notifications")
def list_my_notifications(
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
):
    with SessionLocal() as db:
        rows = db.scalars(
            select(Notification)
            .where(Notification.user_id == current_user.id)
            .order_by(Notification.created_at.desc())
            .limit(limit)
        ).all()
        return [
            {
                "id": str(n.id),
                "event_type": n.event_type,
                "title": n.title,
                "body": n.body,
                "read_at": n.read_at.isoformat() if n.read_at else None,
                "created_at": n.created_at.isoformat(),
            }
            for n in rows
        ]


@router.post("/notifications/{notification_id}/read")
def mark_notification_read(
    notification_id: UUID,
    current_user: User = Depends(get_current_user),
):
    with SessionLocal() as db:
        notif = db.scalar(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.user_id == current_user.id,
            )
        )
        if notif is None:
            raise HTTPException(status_code=404, detail="Notification not found")
        if notif.read_at is None:
            notif.read_at = datetime.now(timezone.utc)
            db.commit()
        return {"id": str(notif.id), "read_at": notif.read_at.isoformat()}
