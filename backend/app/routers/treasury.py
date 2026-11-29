from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import Beneficiary, ScheduledTransfer, User
from app.db.session import SessionLocal
from app.security.dependencies import get_current_user
from app.security.permissions import Permission, has_permission
from app.services.audit import get_client_ip, get_request_id, record_audit_event
from app.services.banking_ops import (
    calculate_scheduled_fee,
    execute_due_scheduled_transfers,
    register_beneficiary,
    run_eod_snapshot,
)
from app.services.treasury import (
    compute_fx_exposure,
    create_fx_quote,
    import_bank_statement_csv,
    match_bank_statements,
    open_dispute_with_provisional_credit,
    resolve_dispute,
)

router = APIRouter()


class FXQuoteCreate(BaseModel):
    base_currency: str = Field(min_length=3, max_length=3)
    target_currency: str = Field(min_length=3, max_length=3)
    source_amount_cents: int = Field(gt=0)


class DisputeCreate(BaseModel):
    transaction_id: UUID
    reason: str


class DisputeResolve(BaseModel):
    outcome: str


class BankStatementImport(BaseModel):
    csv_content: str = Field(min_length=10)


@router.post("/fx/quotes", status_code=status.HTTP_201_CREATED)
def lock_fx_quote(body: FXQuoteCreate, current_user: User = Depends(get_current_user)):
    with SessionLocal() as db:
        q = create_fx_quote(
            db,
            user_id=current_user.id,
            base_currency=body.base_currency.upper(),
            target_currency=body.target_currency.upper(),
            source_amount_cents=body.source_amount_cents,
        )
        db.commit()
        return {
            "quote_id": str(q.id),
            "base_currency": q.base_currency,
            "target_currency": q.target_currency,
            "rate_scaled": q.rate_scaled,
            "fee_bps": q.fee_bps,
            "source_amount_cents": q.source_amount_cents,
            "converted_amount_cents": q.converted_amount_cents,
            "fee_cents": q.fee_cents,
            "expires_at": q.expires_at.isoformat(),
        }


@router.get("/fx/exposure", status_code=status.HTTP_200_OK)
def get_fx_exposure(current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.MONITORING_READ):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        return compute_fx_exposure(db)


@router.post("/disputes", status_code=status.HTTP_201_CREATED)
def open_dispute(body: DisputeCreate, request: Request, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.FRAUD_ALERT_RESOLVE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        d = open_dispute_with_provisional_credit(db, transaction_id=body.transaction_id, opened_by=current_user.id, reason=body.reason)
        record_audit_event(db, action="DISPUTE_OPENED", resource_type="DISPUTE", resource_id=d.id, actor_id=current_user.id, actor_role=current_user.role, ip_address=get_client_ip(request), request_id=get_request_id(request), after={"reason": d.reason, "status": d.status})
        db.commit()
        return {"dispute_id": str(d.id), "status": d.status, "provisional_tx_id": str(d.provisional_tx_id), "deadline_at": d.deadline_at.isoformat()}


@router.post("/disputes/{dispute_id}/resolve", status_code=status.HTTP_200_OK)
def resolve_dispute_endpoint(dispute_id: UUID, body: DisputeResolve, request: Request, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.FRAUD_ALERT_RESOLVE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        d = resolve_dispute(db, dispute_id=dispute_id, outcome=body.outcome)
        record_audit_event(db, action="DISPUTE_RESOLVED", resource_type="DISPUTE", resource_id=d.id, actor_id=current_user.id, actor_role=current_user.role, ip_address=get_client_ip(request), request_id=get_request_id(request), after={"status": d.status})
        db.commit()
        return {"dispute_id": str(d.id), "status": d.status}


@router.post("/reconciliation/statements/import", status_code=status.HTTP_200_OK)
def import_and_match_bank_statement(body: BankStatementImport, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        imported = import_bank_statement_csv(db, body.csv_content)
        result = match_bank_statements(db)
        db.commit()
        return {"imported": imported, **result}


class BeneficiaryCreate(BaseModel):
    account_number: str = Field(min_length=15, max_length=34)
    name: str = Field(min_length=2, max_length=120)


@router.post("/beneficiaries", status_code=status.HTTP_201_CREATED)
def add_beneficiary(body: BeneficiaryCreate, current_user: User = Depends(get_current_user)):
    with SessionLocal() as db:
        ben = register_beneficiary(db, owner_user_id=current_user.id, account_number=body.account_number, name=body.name)
        db.commit()
        return {
            "id": str(ben.id),
            "account_number": ben.account_number,
            "name": ben.name,
            "cooling_off_until": ben.cooling_off_until.isoformat(),
        }


@router.get("/beneficiaries", status_code=status.HTTP_200_OK)
def list_beneficiaries(current_user: User = Depends(get_current_user)):
    with SessionLocal() as db:
        rows = db.scalars(
            select(Beneficiary).where(Beneficiary.owner_user_id == current_user.id).order_by(Beneficiary.created_at.desc())
        ).all()
        return [
            {
                "id": str(b.id),
                "account_number": b.account_number,
                "name": b.name,
                "cooling_off_until": b.cooling_off_until.isoformat(),
            }
            for b in rows
        ]


@router.post("/admin/eod/run", status_code=status.HTTP_200_OK)
def trigger_eod_run(business_date: date | None = None, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    target_date = business_date or date.today()
    with SessionLocal() as db:
        run = run_eod_snapshot(db, target_date)
        db.commit()
        return {
            "business_date": run.business_date.isoformat(),
            "status": run.status,
            "trial_balance_ok": run.trial_balance_ok,
            "snapshots_written": run.snapshots_written,
        }


@router.get("/fees/quote", status_code=status.HTTP_200_OK)
def quote_fee(product: str, customer_tier: str, amount_cents: int, _user: User = Depends(get_current_user)):
    with SessionLocal() as db:
        fee = calculate_scheduled_fee(db, product=product, customer_tier=customer_tier, amount_cents=amount_cents)
        return {"product": product, "customer_tier": customer_tier, "amount_cents": amount_cents, "fee_cents": fee}


class ScheduledTransferCreate(BaseModel):
    source_account_id: UUID
    destination_account_id: UUID
    amount_cents: int = Field(gt=0)
    description: str = Field(default="", max_length=255)
    schedule_date: date


@router.post("/transfers/scheduled", status_code=status.HTTP_201_CREATED)
def create_scheduled_transfer(body: ScheduledTransferCreate, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.TRANSFER_CREATE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    if body.source_account_id == body.destination_account_id:
        raise HTTPException(status_code=400, detail="Source and destination must differ")
    with SessionLocal() as db:
        sched = ScheduledTransfer(
            user_id=current_user.id,
            source_account_id=body.source_account_id,
            destination_account_id=body.destination_account_id,
            amount_cents=body.amount_cents,
            description=body.description,
            schedule_date=body.schedule_date,
            status="SCHEDULED",
        )
        db.add(sched)
        db.commit()
        return {"id": str(sched.id), "status": sched.status, "schedule_date": sched.schedule_date.isoformat()}


@router.post("/transfers/scheduled/{scheduled_id}/cancel", status_code=status.HTTP_200_OK)
def cancel_scheduled_transfer(scheduled_id: UUID, current_user: User = Depends(get_current_user)):
    with SessionLocal() as db:
        sched = db.scalar(
            select(ScheduledTransfer)
            .where(ScheduledTransfer.id == scheduled_id, ScheduledTransfer.user_id == current_user.id)
            .with_for_update()
        )
        if sched is None:
            raise HTTPException(status_code=404, detail="Scheduled transfer not found")
        if sched.status != "SCHEDULED":
            raise HTTPException(status_code=409, detail=f"Cannot cancel transfer in status {sched.status}")
        sched.status = "CANCELLED"
        db.commit()
        return {"id": str(sched.id), "status": sched.status}


@router.post("/admin/transfers/scheduled/run", status_code=status.HTTP_200_OK)
def run_scheduled_transfers_job(run_date: date | None = None, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.USER_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        result = execute_due_scheduled_transfers(db, run_date=run_date)
        db.commit()
        return result
