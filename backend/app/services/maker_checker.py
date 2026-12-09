from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any, Literal
from uuid import UUID

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Account, AccountType, ChangeRequest, User
from app.security.permissions import Role
from app.security.tokens import revoke_all_user_sessions
from app.services.audit import record_audit_event
from app.services.ledger import (
    AccountNotFound,
    EntryInput,
    compute_request_hash,
    get_active_holds_total,
    get_balance,
    get_system_account,
    post_transaction,
)

ALLOWED_ROLES = {r.value for r in Role}
ALLOWED_ACCOUNT_STATUSES = {"ACTIVE", "FROZEN", "DORMANT", "CLOSED"}
MAX_MANUAL_DEPOSIT_CENTS = 100_000_000  # 1,000,000.00 major units per maker-checker deposit
MIN_CHANGE_TTL_HOURS = 1
MAX_CHANGE_TTL_HOURS = 72


class RoleChangePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    role: Literal["CUSTOMER", "ADMIN", "FRAUD_ANALYST", "AUDITOR", "COMPLIANCE_OFFICER", "SUPPORT"]


class UserStatusPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID
    status: Literal["ACTIVE", "SUSPENDED", "DISABLED"]
    reason: str | None = Field(default=None, max_length=255)


class AccountStatusPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: UUID
    status: Literal["ACTIVE", "FROZEN", "DORMANT", "CLOSED"]
    reason: str | None = Field(default=None, max_length=255)


class ManualDepositPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_id: UUID
    amount_cents: int = Field(gt=0, le=MAX_MANUAL_DEPOSIT_CENTS, strict=True)
    description: str = Field(default="Maker-checker manual deposit", max_length=255)


class MfaResetPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: UUID


CHANGE_PAYLOAD_MODELS: dict[str, type[BaseModel]] = {
    "ROLE_CHANGE": RoleChangePayload,
    "USER_STATUS": UserStatusPayload,
    "ACCOUNT_STATUS": AccountStatusPayload,
    "MANUAL_DEPOSIT": ManualDepositPayload,
    "MFA_RESET": MfaResetPayload,
}


def validate_change_payload(change_type: str, payload: dict[str, Any]) -> dict[str, Any]:
    model_cls = CHANGE_PAYLOAD_MODELS.get(change_type)
    if model_cls is None:
        raise HTTPException(status_code=422, detail=f"Unsupported change request type: {change_type}")
    try:
        parsed = model_cls.model_validate(payload)
    except ValidationError as exc:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        raise HTTPException(status_code=422, detail=errors) from exc
    return parsed.model_dump(mode="json")


def _parse_handler_payload(model_cls: type[BaseModel], payload: dict[str, Any]) -> BaseModel:
    clean = {k: v for k, v in payload.items() if k != "_change_request_id"}
    try:
        return model_cls.model_validate(clean)
    except ValidationError as exc:
        errors = [{"loc": list(e["loc"]), "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        raise HTTPException(status_code=422, detail=errors) from exc


def _handle_role_change(db: Session, payload: dict[str, Any], _approver_id: UUID) -> dict[str, Any]:
    data = _parse_handler_payload(RoleChangePayload, payload)
    assert isinstance(data, RoleChangePayload)
    if data.role not in ALLOWED_ROLES:
        raise HTTPException(status_code=422, detail="Invalid role in change request")
    target = db.scalar(select(User).where(User.id == data.user_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="Target user not found")
    if target.role == "ADMIN" and target.status == "ACTIVE" and data.role != "ADMIN":
        active_admins = int(
            db.scalar(select(func.count()).select_from(User).where(User.role == "ADMIN", User.status == "ACTIVE")) or 0
        )
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="Cannot demote the last active admin")
    old_role = target.role
    target.role = data.role
    return {"user_id": str(target.id), "old_role": old_role, "new_role": data.role}


def _handle_user_status(db: Session, payload: dict[str, Any], _approver_id: UUID) -> dict[str, Any]:
    data = _parse_handler_payload(UserStatusPayload, payload)
    assert isinstance(data, UserStatusPayload)
    target = db.scalar(select(User).where(User.id == data.user_id).with_for_update())
    if target is None:
        raise HTTPException(status_code=404, detail="Target user not found")
    if target.role == "ADMIN" and target.status == "ACTIVE" and data.status != "ACTIVE":
        active_admins = int(
            db.scalar(select(func.count()).select_from(User).where(User.role == "ADMIN", User.status == "ACTIVE")) or 0
        )
        if active_admins <= 1:
            raise HTTPException(status_code=409, detail="Cannot disable the last active admin")
    old_status = target.status
    target.status = data.status
    if data.status != "ACTIVE":
        revoke_all_user_sessions(db, target.id)
    return {"user_id": str(target.id), "old_status": old_status, "new_status": data.status}


def _handle_account_status(db: Session, payload: dict[str, Any], approver_id: UUID) -> dict[str, Any]:
    data = _parse_handler_payload(AccountStatusPayload, payload)
    assert isinstance(data, AccountStatusPayload)
    reason = (data.reason or "Maker-checker approved").strip() or "Maker-checker approved"
    if data.status not in ALLOWED_ACCOUNT_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid account status")
    acct = db.scalar(select(Account).where(Account.id == data.account_id).with_for_update())
    if acct is None:
        raise HTTPException(status_code=404, detail="Account not found")
    if acct.account_type != AccountType.CUSTOMER:
        raise HTTPException(status_code=400, detail="Cannot change status of system accounts")
    if acct.status == "CLOSED" and data.status != "CLOSED":
        raise HTTPException(status_code=409, detail="Closed accounts cannot be reopened")
    if data.status == "CLOSED" and (get_balance(db, acct.id) != 0 or get_active_holds_total(db, acct.id) > 0):
        raise HTTPException(status_code=409, detail="Cannot close account with non-zero balance or active holds")
    old_status = acct.status
    acct.status = data.status
    acct.status_reason = reason
    acct.status_changed_by = approver_id
    acct.status_changed_at = datetime.now(timezone.utc)
    return {"account_id": str(acct.id), "old_status": old_status, "new_status": data.status}


def _handle_manual_deposit(db: Session, payload: dict[str, Any], _approver_id: UUID) -> dict[str, Any]:
    data = _parse_handler_payload(ManualDepositPayload, payload)
    assert isinstance(data, ManualDepositPayload)
    acct = db.get(Account, data.account_id)
    if acct is None or acct.account_type != AccountType.CUSTOMER:
        raise HTTPException(status_code=404, detail="Customer account not found")
    if getattr(acct, "status", "ACTIVE") != "ACTIVE":
        raise HTTPException(status_code=403, detail=f"Account is {acct.status.lower()} and cannot accept deposits")
    try:
        funding = get_system_account(db, "SYSTEM_FUNDING", acct.currency)
    except AccountNotFound as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    req_id = str(payload.get("_change_request_id", ""))
    tx = post_transaction(
        session=db,
        idempotency_key=f"cr-deposit:{req_id}",
        idempotency_scope="system:maker_checker_deposit",
        request_hash=compute_request_hash(
            {"change_request_id": req_id, "account_id": str(acct.id), "amount_cents": data.amount_cents}
        ),
        entries=[EntryInput(funding.id, -data.amount_cents), EntryInput(acct.id, data.amount_cents)],
        description=data.description,
        commit=False,
    )
    return {"transaction_id": str(tx.id), "account_id": str(acct.id), "amount_cents": data.amount_cents}


def _handle_mfa_reset(db: Session, payload: dict[str, Any], _approver_id: UUID) -> dict[str, Any]:
    data = _parse_handler_payload(MfaResetPayload, payload)
    assert isinstance(data, MfaResetPayload)
    target = db.scalar(select(User).where(User.id == data.user_id).with_for_update())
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
    "USER_STATUS": _handle_user_status,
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
    if ttl_hours < MIN_CHANGE_TTL_HOURS or ttl_hours > MAX_CHANGE_TTL_HOURS:
        raise HTTPException(
            status_code=422,
            detail=f"ttl_hours must be between {MIN_CHANGE_TTL_HOURS} and {MAX_CHANGE_TTL_HOURS}",
        )
    clean_payload = validate_change_payload(change_type, payload)
    cr = ChangeRequest(
        type=change_type,
        payload=clean_payload,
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
        after={"type": change_type, "payload": clean_payload},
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
