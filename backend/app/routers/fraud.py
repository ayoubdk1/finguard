import base64
import logging
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select

from app.db.models import (
    Account,
    FraudAlert,
    FraudAlertStatus,
    ModelRegistry,
    OutboxEvent,
    ProcessedEvent,
    User,
)
from app.db.session import SessionLocal
from app.schemas.fraud import FraudAlertResponse, FraudAssignRequest, FraudResolutionRequest
from app.schemas.risk import RiskAssessmentRequest
from app.security.dependencies import get_current_user
from app.security.permissions import Permission, has_permission
from app.security.tokens import (
    revoke_all_user_sessions,
)
from app.services.audit import get_client_ip, get_request_id, record_audit_event
from app.services.ml_governance import deploy_model_version, get_active_fraud_thresholds, register_model_version
from app.services.risk_assessment import assess_transaction_risk

logger = logging.getLogger("finguard.security")

router = APIRouter()



@router.get("/fraud/alerts", response_model=list[FraudAlertResponse])
def list_fraud_alerts(
    response: Response,
    status_filter: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.FRAUD_ALERT_READ):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as db:
        query = select(FraudAlert)
        if status_filter:
            query = query.where(FraudAlert.status == status_filter.upper())
        if cursor:
            try:
                raw = base64.urlsafe_b64decode(cursor.encode("ascii")).decode("utf-8")
                ts_str, aid_str = raw.split("|", 1)
                c_ts = datetime.fromisoformat(ts_str)
                c_id = UUID(aid_str)
            except (ValueError, TypeError) as exc:
                logger.warning("Invalid pagination cursor: %s", exc)
                raise HTTPException(status_code=400, detail="Invalid pagination cursor") from exc
            query = query.where(
                or_(
                    FraudAlert.created_at < c_ts,
                    (FraudAlert.created_at == c_ts) & (FraudAlert.id < c_id),
                )
            )
        rows = list(
            db.scalars(
                query.order_by(FraudAlert.created_at.desc(), FraudAlert.id.desc()).limit(limit + 1)
            ).all()
        )
        alerts = rows[:limit]
        if len(rows) > limit and alerts:
            last = alerts[-1]
            tok = base64.urlsafe_b64encode(f"{last.created_at.isoformat()}|{last.id}".encode("utf-8")).decode("ascii")
            response.headers["X-Next-Cursor"] = tok
        return [
FraudAlertResponse(
            id=a.id, transaction_id=a.transaction_id, account_id=a.account_id,
            risk_score=float(a.risk_score) / 1000.0,
            reasons=list(a.reasons or []) if isinstance(a.reasons, list) else [str(a.reasons)],
            status=a.status.value if hasattr(a.status, "value") else str(a.status),
            analyst_id=a.analyst_id, assigned_to=a.assigned_to, analyst_notes=a.analyst_notes,
            created_at=a.created_at, investigated_at=a.investigated_at, sla_due_at=a.sla_due_at, resolved_at=a.resolved_at,
        )
            for a in alerts
        ]


@router.post("/fraud/alerts/{alert_id}/investigate", response_model=FraudAlertResponse)
def start_investigation(
    alert_id: UUID,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.FRAUD_ALERT_RESOLVE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as db:
        alert = db.get(FraudAlert, alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="Fraud alert not found")

        current_status = alert.status.value if hasattr(alert.status, "value") else str(alert.status)
        if current_status != FraudAlertStatus.PENDING.value:
            raise HTTPException(
                status_code=409,
                detail=f"Invalid alert state transition from {current_status} to INVESTIGATING",
            )
        alert.status = FraudAlertStatus.INVESTIGATING
        alert.analyst_id = current_user.id
        alert.assigned_to = alert.assigned_to or current_user.id
        alert.investigated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(alert)
        return FraudAlertResponse(
            id=alert.id, transaction_id=alert.transaction_id, account_id=alert.account_id,
            risk_score=float(alert.risk_score) / 1000.0,
            reasons=list(alert.reasons or []) if isinstance(alert.reasons, list) else [str(alert.reasons)],
            status=alert.status.value if hasattr(alert.status, "value") else str(alert.status),
            analyst_id=alert.analyst_id, assigned_to=alert.assigned_to, analyst_notes=alert.analyst_notes,
            created_at=alert.created_at, investigated_at=alert.investigated_at, sla_due_at=alert.sla_due_at, resolved_at=alert.resolved_at,
        )


@router.post("/fraud/alerts/{alert_id}/resolve", response_model=FraudAlertResponse)
def resolve_alert(
    alert_id: UUID,
    payload: FraudResolutionRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(current_user.role, Permission.FRAUD_ALERT_RESOLVE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    with SessionLocal() as db:
        alert = db.get(FraudAlert, alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="Fraud alert not found")

        current_status = alert.status.value if hasattr(alert.status, "value") else str(alert.status)
        if current_status not in (FraudAlertStatus.PENDING.value, FraudAlertStatus.INVESTIGATING.value):
            raise HTTPException(
                status_code=409,
                detail=f"Invalid alert state transition from {current_status} to {payload.decision}",
            )
        alert.status = FraudAlertStatus(payload.decision)
        alert.analyst_id = current_user.id
        alert.analyst_notes = payload.analyst_notes
        alert.resolved_at = datetime.now(timezone.utc)

        if payload.decision == FraudAlertStatus.BLOCKED.value:
            flagged_account = db.get(Account, alert.account_id)
            if flagged_account is not None and flagged_account.user_id is not None:
                owner = db.get(User, flagged_account.user_id)
                if owner is not None:
                    owner.status = "SUSPENDED"
                    revoke_all_user_sessions(db, owner.id)

        record_audit_event(
            db,
            action="FRAUD_ALERT_RESOLVED",
            resource_type="FRAUD_ALERT",
            resource_id=alert.id,
            actor_id=current_user.id,
            actor_role=current_user.role,
            ip_address=get_client_ip(request),
            request_id=get_request_id(request),
            before={"status": current_status},
            after={"status": payload.decision, "analyst_notes": payload.analyst_notes},
        )
        db.commit()
        db.refresh(alert)
        return FraudAlertResponse(
            id=alert.id, transaction_id=alert.transaction_id, account_id=alert.account_id,
            risk_score=float(alert.risk_score) / 1000.0,
            reasons=list(alert.reasons or []) if isinstance(alert.reasons, list) else [str(alert.reasons)],
            status=alert.status.value if hasattr(alert.status, "value") else str(alert.status),
            analyst_id=alert.analyst_id, assigned_to=alert.assigned_to, analyst_notes=alert.analyst_notes,
            created_at=alert.created_at, investigated_at=alert.investigated_at, sla_due_at=alert.sla_due_at, resolved_at=alert.resolved_at,
        )




@router.post("/fraud/alerts/{alert_id}/assign", response_model=FraudAlertResponse)
def assign_alert(alert_id: UUID, payload: FraudAssignRequest, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.FRAUD_ALERT_RESOLVE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        alert = db.get(FraudAlert, alert_id)
        if alert is None:
            raise HTTPException(status_code=404, detail="Fraud alert not found")
        cur = alert.status.value if hasattr(alert.status, "value") else str(alert.status)
        if cur in (FraudAlertStatus.APPROVED.value, FraudAlertStatus.BLOCKED.value):
            raise HTTPException(status_code=409, detail=f"Cannot assign resolved alert in status {cur}")
        target_id = payload.analyst_id or current_user.id
        if db.get(User, target_id) is None:
            raise HTTPException(status_code=404, detail="Assignee user not found")
        alert.assigned_to = target_id
        db.commit()
        db.refresh(alert)
        return FraudAlertResponse(
            id=alert.id, transaction_id=alert.transaction_id, account_id=alert.account_id,
            risk_score=float(alert.risk_score) / 1000.0,
            reasons=list(alert.reasons or []) if isinstance(alert.reasons, list) else [str(alert.reasons)],
            status=alert.status.value if hasattr(alert.status, "value") else str(alert.status),
            analyst_id=alert.analyst_id, assigned_to=alert.assigned_to, analyst_notes=alert.analyst_notes,
            created_at=alert.created_at, investigated_at=alert.investigated_at, sla_due_at=alert.sla_due_at, resolved_at=alert.resolved_at,
        )

@router.post("/risk/assess")
def assess_risk_endpoint(
    data: RiskAssessmentRequest,
    current_user: User = Depends(get_current_user),
):
    if not has_permission(
        current_user.role, Permission.RISK_ASSESS
    ):
        raise HTTPException(
            status_code=403, detail="Insufficient permissions"
        )
    result = assess_transaction_risk(
        amount_cents=data.amount_cents,
        transfers_last_10min=data.transfers_last_10min,
        account_age_minutes=data.account_age_minutes,
        failed_transfers_last_hour=data.failed_transfers_last_hour,
    )

    return result


@router.get("/monitoring/events")
def get_event_monitoring(
    current_user: User = Depends(get_current_user),
):
    if not has_permission(
        current_user.role, Permission.MONITORING_READ
    ):
        raise HTTPException(
            status_code=403, detail="Insufficient permissions"
        )
    with SessionLocal() as db:

        # =============================================
        # 1. EVENT STATISTICS
        # =============================================
        total_events = db.scalar(
            select(func.count())
            .select_from(OutboxEvent)
        ) or 0

        pending_events = db.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None))
        ) or 0

        published_events = db.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(OutboxEvent.published_at.is_not(None))
        ) or 0

        processed_events = db.scalar(
            select(func.count())
            .select_from(ProcessedEvent)
        ) or 0

        # =============================================
        # 2. RECENT EVENTS WITH CONSUMER STATUS (LEFT JOIN)
        # =============================================
        recent_rows = db.execute(
            select(OutboxEvent, ProcessedEvent.processed_at)
            .outerjoin(
                ProcessedEvent,
                OutboxEvent.id == ProcessedEvent.event_id,
            )
            .order_by(OutboxEvent.created_at.desc())
            .limit(10)
        ).all()

        recent_events = []
        for event, processed_at in recent_rows:
            if processed_at is not None:
                status = "PROCESSED"
            elif event.published_at is not None:
                status = "PUBLISHED"
            else:
                status = "PENDING"

            recent_events.append({
                "event_id": str(event.id),
                "event_type": event.event_type,
                "aggregate_id": str(event.aggregate_id),
                "created_at": event.created_at.isoformat(),
                "published_at": (
                    event.published_at.isoformat()
                    if event.published_at
                    else None
                ),
                "processed_at": (
                    processed_at.isoformat()
                    if processed_at
                    else None
                ),
                "publish_attempts": event.publish_attempts,
                "status": status,
            })

    return {
        "total_events": total_events,
        "pending_events": pending_events,
        "published_events": published_events,
        "processed_events": processed_events,
        "recent_events": recent_events,
    }


class ModelRegisterRequest(BaseModel):
    version: str = Field(min_length=1, max_length=40)
    sha256: str = Field(min_length=64, max_length=64)
    metrics: dict


@router.post("/fraud/models", status_code=201)
def register_fraud_model(body: ModelRegisterRequest, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        rec = register_model_version(db, version=body.version, sha256=body.sha256, metrics=body.metrics)
        db.commit()
        return {"version": rec.version, "sha256": rec.sha256, "status": rec.status}


@router.post("/fraud/models/{version}/deploy", status_code=200)
def deploy_fraud_model(version: str, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        rec = deploy_model_version(db, version=version, approver_id=current_user.id)
        db.commit()
        return {"version": rec.version, "status": rec.status, "deployed_at": rec.deployed_at.isoformat() if rec.deployed_at else None}


@router.get("/fraud/models", status_code=200)
def list_fraud_models(current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.FRAUD_ALERT_READ):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        rows = db.scalars(select(ModelRegistry).order_by(ModelRegistry.created_at.desc())).all()
        return [{"version": r.version, "sha256": r.sha256, "status": r.status, "metrics": r.metrics} for r in rows]


@router.get("/fraud/thresholds", status_code=200)
def read_active_fraud_thresholds(current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.FRAUD_ALERT_READ):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        t = get_active_fraud_thresholds(db)
        if t is None:
            raise HTTPException(status_code=404, detail="No active fraud thresholds")
        return {
            "version": t.version,
            "alert_threshold": t.alert_threshold,
            "review_threshold": t.review_threshold,
            "hold_threshold": t.hold_threshold,
        }
