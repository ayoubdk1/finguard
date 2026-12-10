import base64
import logging
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import or_, select

from app.db.models import (
    AuditLog,
    ChangeRequest,
    LoginHistory,
    User,
)
from app.db.session import SessionLocal
from app.schemas.auth import (
    AdminCreateUserRequest,
    AdminResetPasswordRequest,
    AdminUpdateUserRequest,
    AdminUserResponse,
    LoginHistoryItem,
    SessionItem,
    SessionListResponse,
)
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password, validate_password_policy
from app.security.permissions import Permission, Role, has_permission
from app.security.tokens import (
    get_active_sessions_for_user,
    revoke_all_user_sessions,
    revoke_session_by_id,
)
from app.services.audit import get_client_ip, get_request_id, record_audit_event
from app.services.maker_checker import approve_change_request, create_change_request, reject_change_request

logger = logging.getLogger("finguard.security")
ALLOWED_ROLES = {r.value for r in Role}

router = APIRouter()



@router.get(
    "/admin/users",
    response_model=list[AdminUserResponse],
    status_code=status.HTTP_200_OK,
)
def admin_list_users(
    response: Response,
    limit: int = Query(default=100, ge=1, le=500),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as session:
        q = select(User)
        if cursor:
            try:
                raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
                ts_str, uid_str = raw.split("|", 1)
                c_ts = datetime.fromisoformat(ts_str)
                c_id = UUID(uid_str)
            except (ValueError, TypeError) as exc:
                logger.warning("Invalid pagination cursor: %s", exc)
                raise HTTPException(status_code=400, detail="Invalid pagination cursor") from exc
            q = q.where(
                or_(
                    User.created_at < c_ts,
                    (User.created_at == c_ts) & (User.id < c_id),
                )
            )
        rows = list(session.scalars(q.order_by(User.created_at.desc(), User.id.desc()).limit(limit + 1)).all())
        users = rows[:limit]
        if len(rows) > limit and users:
            last = users[-1]
            tok = base64.urlsafe_b64encode(f"{last.created_at.isoformat()}|{last.id}".encode("utf-8")).decode("ascii")
            response.headers["X-Next-Cursor"] = tok
        return users


@router.post(
    "/admin/users",
    response_model=AdminUserResponse,
    status_code=status.HTTP_201_CREATED,
)
def admin_create_user(
    payload: AdminCreateUserRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    if payload.role not in ALLOWED_ROLES:
        raise HTTPException(status_code=422, detail="Invalid role")
    if payload.role == "ADMIN":
        raise HTTPException(
            status_code=409,
            detail="Creating an ADMIN user requires four-eyes approval via /admin/change-requests (ROLE_CHANGE)",
        )
    try:
        validate_password_policy(payload.password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    with SessionLocal() as session:
        existing = session.scalar(
            select(User).where(User.email == payload.email)
        )
        if existing is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Email already registered",
            )

        user = User(
            email=payload.email,
            full_name=payload.full_name,
            password_hash=hash_password(payload.password),
            role=payload.role,
            status=payload.status,
        )
        session.add(user)
        session.flush()
        record_audit_event(
            session,
            action="USER_CREATED",
            resource_type="USER",
            resource_id=user.id,
            actor_id=current_user.id,
            ip_address=get_client_ip(request),
            request_id=get_request_id(request),
            details={"role": user.role, "status": user.status},
        )
        session.commit()
        session.refresh(user)
        return user


@router.patch(
    "/admin/users/{user_id}",
    response_model=AdminUserResponse,
    status_code=status.HTTP_200_OK,
)
def admin_update_user(
    user_id: UUID,
    payload: AdminUpdateUserRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")

        if payload.role is not None and payload.role not in ALLOWED_ROLES:
            raise HTTPException(status_code=422, detail="Invalid role")
        if payload.role is not None and payload.role != user.role:
            raise HTTPException(
                status_code=409,
                detail="Role changes require four-eyes approval via /admin/change-requests (ROLE_CHANGE)",
            )
        if user.role == "ADMIN" and payload.status is not None and payload.status != user.status:
            raise HTTPException(
                status_code=409,
                detail="Admin status changes require four-eyes approval via /admin/change-requests (USER_STATUS)",
            )
        old_status = user.status
        if payload.full_name is not None:
            user.full_name = payload.full_name
        if payload.status is not None:
            user.status = payload.status
            if payload.status != "ACTIVE":
                revoke_all_user_sessions(session, user.id)
        if payload.status is not None and payload.status != old_status:
            record_audit_event(
                session,
                action="USER_STATUS_CHANGED",
                resource_type="USER",
                resource_id=user.id,
                actor_id=current_user.id,
                actor_role=current_user.role,
                ip_address=get_client_ip(request),
                request_id=get_request_id(request),
                before={"status": old_status},
                after={"status": payload.status},
                details={"from": old_status, "to": payload.status},
            )

        session.commit()
        session.refresh(user)
        return user


@router.post(
    "/admin/users/{user_id}/reset-password",
    status_code=status.HTTP_200_OK,
)
def admin_reset_user_password(
    user_id: UUID,
    payload: AdminResetPasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    try:
        validate_password_policy(payload.new_password)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")

        user.password_hash = hash_password(payload.new_password)
        revoke_all_user_sessions(session, user.id)
        record_audit_event(session, action="ADMIN_PASSWORD_RESET", resource_type="USER", resource_id=user.id, actor_id=current_user.id, ip_address=get_client_ip(request), request_id=get_request_id(request))
        session.commit()
        return {"status": "password_reset_by_admin"}


@router.get(
    "/admin/users/{user_id}/login-history",
    response_model=list[LoginHistoryItem],
    status_code=status.HTTP_200_OK,
)
def admin_get_login_history(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")

        rows = session.scalars(
            select(LoginHistory)
            .where(LoginHistory.user_id == user_id)
            .order_by(LoginHistory.created_at.desc())
            .limit(50)
        ).all()
        return rows


@router.get(
    "/admin/users/{user_id}/sessions",
    response_model=SessionListResponse,
    status_code=status.HTTP_200_OK,
)
def admin_list_user_sessions(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as session:
        user = session.get(User, user_id)
        if user is None:
            raise HTTPException(status_code=404, detail="User not found")

        active_tokens = get_active_sessions_for_user(session, user_id)
        items = [SessionItem.model_validate(tok) for tok in active_tokens]
        return SessionListResponse(sessions=items, total_active=len(items))


@router.delete(
    "/admin/users/{user_id}/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def admin_revoke_user_session(
    user_id: UUID,
    session_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as session:
        revoked = revoke_session_by_id(session, session_id, user_id)
        if not revoked:
            raise HTTPException(status_code=404, detail="Session not found")
        record_audit_event(
            session,
            action="ADMIN_SESSION_REVOKED",
            resource_type="USER",
            resource_id=user_id,
            actor_id=current_user.id,
            ip_address=get_client_ip(request),
            request_id=get_request_id(request),
            details={"session_id": str(session_id)},
        )
        session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/admin/audit-logs", status_code=status.HTTP_200_OK)
def admin_list_audit_logs(limit: int = 100, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as session:
        rows = session.scalars(select(AuditLog).order_by(AuditLog.created_at.desc()).limit(min(limit, 500))).all()
        return [
            {
                "id": str(r.id),
                "actor_id": str(r.actor_id) if r.actor_id else None,
                "action": r.action,
                "resource_type": r.resource_type,
                "resource_id": r.resource_id,
                "details": r.details,
                "ip_address": r.ip_address,
                "request_id": r.request_id,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]


@router.get("/audit", status_code=status.HTTP_200_OK)
def auditor_list_audit_log(
    limit: int = Query(default=50, ge=1, le=500),
    cursor: str | None = Query(default=None),
    action: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
):
    if current_user.role != "AUDITOR":
        raise HTTPException(status_code=403, detail="AUDITOR role required")
    with SessionLocal() as session:
        q = select(AuditLog)
        if action:
            q = q.where(AuditLog.action == action)
        if cursor:
            try:
                raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
                ts_str, aid_str = raw.split("|", 1)
                c_ts = datetime.fromisoformat(ts_str)
                c_id = UUID(aid_str)
            except (ValueError, TypeError) as exc:
                logger.warning("Invalid pagination cursor: %s", exc)
                raise HTTPException(status_code=400, detail="Invalid pagination cursor") from exc
            q = q.where(
                or_(
                    AuditLog.created_at < c_ts,
                    (AuditLog.created_at == c_ts) & (AuditLog.id < c_id),
                )
            )
        rows = list(session.scalars(q.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(limit + 1)).all())
        page = rows[:limit]
        next_cursor: str | None = None
        if len(rows) > limit and page:
            last = page[-1]
            next_cursor = base64.urlsafe_b64encode(f"{last.created_at.isoformat()}|{last.id}".encode("utf-8")).decode("ascii")
        return {
            "items": [
                {
                    "id": str(r.id),
                    "actor_id": str(r.actor_id) if r.actor_id else None,
                    "actor_role": r.actor_role,
                    "action": r.action,
                    "resource_type": r.resource_type,
                    "resource_id": r.resource_id,
                    "details": r.details,
                    "before": r.before,
                    "after": r.after,
                    "ip_address": r.ip_address,
                    "request_id": r.request_id,
                    "prev_hash": r.prev_hash,
                    "hash": r.hash,
                    "created_at": r.created_at.isoformat(),
                }
                for r in page
            ],
            "next_cursor": next_cursor,
        }


class ChangeRequestCreate(BaseModel):
    type: str
    payload: dict
    ttl_hours: int = Field(default=24, ge=1, le=72)


@router.post("/admin/change-requests", status_code=status.HTTP_201_CREATED)
def admin_create_change_request(
    body: ChangeRequestCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.CHANGE_REQUEST):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as session:
        cr = create_change_request(
            session,
            change_type=body.type,
            payload=body.payload,
            actor=current_user,
            ttl_hours=body.ttl_hours,
            ip_address=get_client_ip(request),
            request_id=get_request_id(request),
        )
        session.commit()
        return {
            "id": str(cr.id),
            "type": cr.type,
            "status": cr.status,
            "requested_by": str(cr.requested_by),
            "expires_at": cr.expires_at.isoformat(),
        }


@router.get("/admin/change-requests", status_code=status.HTTP_200_OK)
def admin_list_change_requests(
    status_filter: str | None = None,
    limit: int = Query(default=50, ge=1, le=500),
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.CHANGE_REQUEST):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as session:
        q = select(ChangeRequest).order_by(ChangeRequest.created_at.desc())
        if status_filter:
            q = q.where(ChangeRequest.status == status_filter.upper())
        rows = session.scalars(q.limit(limit)).all()
        return [
            {
                "id": str(r.id),
                "type": r.type,
                "payload": r.payload,
                "status": r.status,
                "requested_by": str(r.requested_by),
                "approved_by": str(r.approved_by) if r.approved_by else None,
                "expires_at": r.expires_at.isoformat(),
                "created_at": r.created_at.isoformat(),
                "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
            }
            for r in rows
        ]


@router.post("/admin/change-requests/{change_request_id}/approve", status_code=status.HTTP_200_OK)
def admin_approve_change_request(
    change_request_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.CHANGE_APPROVE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as session:
        cr, result = approve_change_request(
            session,
            change_request_id=change_request_id,
            approver=current_user,
            ip_address=get_client_ip(request),
            request_id=get_request_id(request),
        )
        session.commit()
        return {
            "id": str(cr.id),
            "type": cr.type,
            "status": cr.status,
            "approved_by": str(cr.approved_by),
            "result": result,
        }


@router.post("/admin/change-requests/{change_request_id}/reject", status_code=status.HTTP_200_OK)
def admin_reject_change_request(
    change_request_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.CHANGE_APPROVE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as session:
        cr = reject_change_request(
            session,
            change_request_id=change_request_id,
            approver=current_user,
            ip_address=get_client_ip(request),
            request_id=get_request_id(request),
        )
        session.commit()
        return {"id": str(cr.id), "type": cr.type, "status": cr.status}
