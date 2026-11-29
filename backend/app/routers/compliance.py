from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.db.models import AmlCase, User
from app.db.session import SessionLocal
from app.security.dependencies import get_current_user
from app.security.permissions import Permission, has_permission
from app.services.audit import get_client_ip, get_request_id, record_audit_event
from app.services.compliance import (
    LocalWatchlistScreeningProvider,
    detect_aml_structuring,
    onboard_customer,
    scrub_customer_pii,
    verify_customer_kyc,
)

router = APIRouter()


class CustomerOnboardRequest(BaseModel):
    user_id: UUID
    legal_name: str = Field(min_length=2, max_length=160)
    dob: date
    nationality: str = Field(min_length=2, max_length=3)
    national_id: str = Field(min_length=4, max_length=64)
    address: str | None = Field(default=None, max_length=255)


class KycVerifyRequest(BaseModel):
    kyc_tier: str = Field(default="TIER_2")
    doc_type: str = Field(min_length=2, max_length=40)
    storage_ref: str = Field(min_length=3, max_length=255)
    sha256: str = Field(min_length=64, max_length=64)


class ScreenNameRequest(BaseModel):
    name: str = Field(min_length=2, max_length=160)


@router.post("/compliance/customers", status_code=status.HTTP_201_CREATED)
def create_customer_profile(body: CustomerOnboardRequest, request: Request, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.COMPLIANCE_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        cust, screening = onboard_customer(
            db,
            user_id=body.user_id,
            legal_name=body.legal_name,
            dob=body.dob,
            nationality=body.nationality,
            national_id=body.national_id,
            address=body.address,
        )
        record_audit_event(db, action="KYC_ONBOARDED", resource_type="CUSTOMER", resource_id=cust.id, actor_id=current_user.id, actor_role=current_user.role, ip_address=get_client_ip(request), request_id=get_request_id(request), after={"kyc_status": cust.kyc_status, "risk_rating": cust.risk_rating})
        db.commit()
        return {"customer_id": str(cust.id), "kyc_status": cust.kyc_status, "risk_rating": cust.risk_rating, "screening": screening}


@router.post("/compliance/customers/{customer_id}/verify", status_code=status.HTTP_200_OK)
def verify_customer_endpoint(customer_id: UUID, body: KycVerifyRequest, request: Request, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.COMPLIANCE_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        cust = verify_customer_kyc(
            db,
            customer_id=customer_id,
            verifier_id=current_user.id,
            kyc_tier=body.kyc_tier,
            doc_type=body.doc_type,
            storage_ref=body.storage_ref,
            doc_sha256=body.sha256,
        )
        record_audit_event(db, action="KYC_VERIFIED", resource_type="CUSTOMER", resource_id=cust.id, actor_id=current_user.id, actor_role=current_user.role, ip_address=get_client_ip(request), request_id=get_request_id(request), after={"kyc_status": cust.kyc_status, "kyc_tier": cust.kyc_tier})
        db.commit()
        return {"customer_id": str(cust.id), "kyc_status": cust.kyc_status, "kyc_tier": cust.kyc_tier}


@router.post("/compliance/customers/{customer_id}/erase", status_code=status.HTTP_200_OK)
def erase_customer_pii_endpoint(customer_id: UUID, request: Request, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.COMPLIANCE_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        cust = scrub_customer_pii(db, customer_id)
        record_audit_event(db, action="CUSTOMER_PII_ERASED", resource_type="CUSTOMER", resource_id=cust.id, actor_id=current_user.id, actor_role=current_user.role, ip_address=get_client_ip(request), request_id=get_request_id(request))
        db.commit()
        return {"customer_id": str(cust.id), "erased": True}


@router.post("/compliance/screen", status_code=status.HTTP_200_OK)
def screen_name_endpoint(body: ScreenNameRequest, current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.COMPLIANCE_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    return LocalWatchlistScreeningProvider().screen_name(body.name)


@router.post("/compliance/aml/scan", status_code=status.HTTP_200_OK)
def run_aml_scan(current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.COMPLIANCE_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        cases = detect_aml_structuring(db)
        db.commit()
        return {"cases_created": len(cases), "case_ids": [str(c.id) for c in cases]}


@router.get("/compliance/aml/cases", status_code=status.HTTP_200_OK)
def list_aml_cases(current_user: User = Depends(get_current_user)):
    if not has_permission(current_user.role, Permission.COMPLIANCE_MANAGE):
        raise HTTPException(status_code=403, detail="Insufficient permissions")
    with SessionLocal() as db:
        rows = db.scalars(select(AmlCase).order_by(AmlCase.created_at.desc()).limit(100)).all()
        return [
            {
                "id": str(c.id),
                "alert_id": str(c.alert_id),
                "status": c.status,
                "due_at": c.due_at.isoformat(),
                "narrative": c.narrative,
            }
            for c in rows
        ]
