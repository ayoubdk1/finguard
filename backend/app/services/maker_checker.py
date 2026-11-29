from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Account, AccountType, ChangeRequest, User
from app.services.audit import record_audit_event
from app.services.ledger import (
    EntryInput,
    compute_request_hash,
    get_active_holds_total,
    get_balance,
    post_transaction,
)

ALLOWED_ROLES = {"CUSTOMER", "FRAUD_ANALYST", "AUDITOR", "ADMIN"}
ALLOWED_ACCOUNT_STATUSES = {"ACTIVE", "FROZEN", "DORMANT", "CLOSED"}
MAX_MANUAL_DEPOSIT_CENTS = 100_000_000  # 1,000,000.00 major units per maker-checker deposit


def _handle_role_change(db: Session, payload: dict[str, Any], _approver_id: UUID) -> dict[str, Any]:
    target_id = UUID(str(payload["user_id"]))
    next_role = str(payload["role"])
    if next_role not in ALLOWED_ROLES:
        raise HTTPException(status_code=422, detail="Invalid role in change request")
    target = db.scalar(select(User).where(User.id == target_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="Target user not found")
    if target.role == "ADMIN" and target.status == "ACTIVE" and next_role != "ADMIN":
        active_admins = int(
            db.scalar(select(func.count()).select_from(User).where(User.role == "ADMIN", User.status == "ACTIVE")) or 0
        )
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="Cannot demote the last active admin")
    old_role = target.role
    target.role = next_role
    return {"user_id": str(target.id), "old_role": old_role, "new_role": next_role}


def _handle_account_status(db: Session, payload: dict[str, Any], approver_id: UUID) -> dict[str, Any]:
    acct_id = UUID(str(payload["account_id"]))
    next_status = str(payload["status"])
    reason = str(payload.get("reason") or "Maker-checker approved")
    if next_status not in ALLOWED_ACCOUNT_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid account status")
    acct = db.scalar(select(Account).where(Account.id == acct_id).with_for_update())
    if acct is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if acct.account_type != AccountType.CUSTOMER:
        raise HTTPException(status_code=400, detail="Cannot change status of system accounts")
    if acct.status == "CLOSED" and next_status != "CLOSED":
        raise HTTPException(status_code=409, detail="Closed accounts cannot be reopened")
    if next_status == "CLOSED" and (get_balance(db, acct.id) != 0 or get_active_holds_total(db, acct.id) > 0):
        raise HTTPException(status_code=409, detail="Cannot close account with non-zero balance or active holds")
    old_status = acct.status
    acct.status = next_status
    acct.status_reason = reason
    acct.status_changed_by = approver_id
    acct.status_changed_at = datetime.now(timezone.utc)
    return {"account_id": str(acct.id), "old_status": old_status, "new_status": next_status}


def _handle_manual_deposit(db: Session, payload: dict[str, Any], _approver_id: UUID) -> dict[str, Any]:
    acct_id = UUID(str(payload["account_id"]))
    amount_cents = int(payload["amount_cents"])
    description = str(payload.get("description") or "Maker-checker manual deposit")
    if amount_cents <= 0 or amount_cents > MAX_MANUAL_DEPOSIT_CENTS:
        raise HTTPException(status_code=422, detail="Deposit amount out of allowed maker-checker bounds")
    acct = db.get(Account, acct_id)
    if acct is None or acct.account_type != AccountType.CUSTOMER:
        raise HTTPException(status_code=404, detail="Customer account not found")
    funding = db.scalar(
        select(Account).where(Account.account_type == AccountType.SYSTEM, Account.name == "SYSTEM_FUNDING", Account.currency == acct.currency)
    )
    if funding is None:
        funding = Account(name="SYSTEM_FUNDING", account_type=AccountType.SYSTEM, currency=acct.currency)
        db.add(funding)
        db.flush()
    req_id = str(payload.get("_change_request_id", ""))
    tx = post_transaction(
        session=db,
        idempotency_key=f"cr-deposit:{req_id}",
        idempotency_scope="system:maker_checker_deposit",
        request_hash=compute_request_hash({"change_request_id": req_id, "account_id": str(acct.id), "amount_cents": amount_cents}),
        entries=[EntryInput(funding.id, -amount_cents), EntryInput(acct.id, amount_cents)],
        description=description,
        commit=False,
    )
    return {"transaction_id": str(tx.id), "account_id": str(acct.id), "amount_cents": amount_cents}


def _handle_mfa_reset(db: Session, payload: dict[str, Any], _approver_id: UUID) -> dict[str, Any]:
    target_id = UUID(str(payload["user_id"]))
    target = db.scalar(select(User).where(User.id == target_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="Target user not found")
    target.mfa_enabled = False
    target.mfa_secret = None
    target.mfa_key_id = None
    target.mfa_last_totp_step = None
    target.mfa_backup_codes = None
    target.mfa_failed_attempts = 0
    target.mfa_locked_until = None
    return {"user_id": str(target.id), "mfa_enabled": False}


CHANGE_HANDLERS: dict[str, Callable[[Session, dict[str, Any], UUID], dict[str, Any]]] = {
    "ROLE_CHANGE": _handle_role_change,
    "ACCOUNT_STATUS": _handle_account_status,
    "MANUAL_DEPOSIT": _handle_manual_deposit,
    "MFA_RESET": _handle_mfa_reset,
}


def create_change_request(
    db: Session,
    *,
    change_type: str,
    payload: dict[str, Any],
    actor: User,
    ttl_hours: int = 24,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ChangeRequest:
    if change_type not in CHANGE_HANDLERS:
        raise HTTPException(status_code=422, detail=f"Unsupported change request type: {change_type}")
    cr = ChangeRequest(
        type=change_type,
        payload=payload,
        requested_by=actor.id,
        status="PENDING",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=ttl_hours),
    )
    db.add(cr)
    db.flush()
    record_audit_event(
        db,
        action="CHANGE_REQUEST_CREATED",
        resource_type="CHANGE_REQUEST",
        resource_id=cr.id,
        actor_id=actor.id,
        actor_role=actor.role,
        ip_address=ip_address,
        request_id=request_id,
        after={"type": change_type, "payload": payload},
    )
    return cr


def approve_change_request(
    db: Session,
    *,
    change_request_id: UUID,
    approver: User,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> tuple[ChangeRequest, dict[str, Any]]:
    cr = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_request_id).with_for_update())
    if cr is None:
        raise HTTPException(status_code=404, detail="Change request not found")
    if cr.status != "PENDING":
        raise HTTPException(status_code=409, detail=f"Change request already {cr.status}")
    now = datetime.now(timezone.utc)
    exp = cr.expires_at if cr.expires_at.tzinfo else cr.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now:
        cr.status = "EXPIRED"
        db.commit()
        raise HTTPException(status_code=409, detail="Change request has expired")
    if cr.requested_by == approver.id:
        raise HTTPException(status_code=409, detail="Four-eyes violation: requester cannot approve own change request")

    handler = CHANGE_HANDLERS.get(cr.type)
    if handler is None:
        raise HTTPException(status_code=422, detail=f"Unsupported change request type: {cr.type}")
    exec_payload = {**cr.payload, "_change_request_id": str(cr.id)}
    result = handler(db, exec_payload, approver.id)
    cr.status = "APPROVED"
    cr.approved_by = approver.id
    cr.resolved_at = now
    record_audit_event(
        db,
        action="CHANGE_REQUEST_APPROVED",
        resource_type="CHANGE_REQUEST",
        resource_id=cr.id,
        actor_id=approver.id,
        actor_role=approver.role,
        ip_address=ip_address,
        request_id=request_id,
        before={"status": "PENDING"},
        after={"status": "APPROVED", "type": cr.type, "result": result},
    )
    return cr, result


def reject_change_request(
    db: Session,
    *,
    change_request_id: UUID,
    approver: User,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ChangeRequest:
    cr = db.scalar(select(ChangeRequest).where(ChangeRequest.id == change_request_id).with_for_update())
    if cr is None:
        raise HTTPException(status_code=404, detail="Change request not found")
    if cr.status != "PENDING":
        raise HTTPException(status_code=409, detail=f"Change request already {cr.status}")
    if cr.requested_by == approver.id:
        raise HTTPException(status_code=409, detail="Four-eyes violation: requester cannot reject own change request")
    cr.status = "REJECTED"
    cr.approved_by = approver.id
    cr.resolved_at = datetime.now(timezone.utc)
    record_audit_event(
        db,
        action="CHANGE_REQUEST_REJECTED",
        resource_type="CHANGE_REQUEST",
        resource_id=cr.id,
        actor_id=approver.id,
        actor_role=approver.role,
        ip_address=ip_address,
        request_id=request_id,
        before={"status": "PENDING"},
        after={"status": "REJECTED", "type": cr.type},
    )
    return cr
