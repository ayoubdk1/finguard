from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Protocol
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import AmlAlert, AmlCase, Customer, KycDocument, LedgerEntry, LimitProfile
from app.security.mfa import decrypt_mfa_secret, encrypt_mfa_secret

DEFAULT_WATCHLIST = (
    "VICTOR VOLKOV",
    "SANCTIONED ENTITY CORP",
    "IVAN PETROV",
    "SHELL HOLDINGS LTD",
)


class ScreeningProvider(Protocol):
    def screen_name(self, name: str) -> dict[str, Any]: ...


class LocalWatchlistScreeningProvider:
    def __init__(self, watchlist: tuple[str, ...] = DEFAULT_WATCHLIST, threshold: float = 0.85) -> None:
        self.watchlist = [w.strip().upper() for w in watchlist]
        self.threshold = threshold

    def screen_name(self, name: str) -> dict[str, Any]:
        norm = " ".join(name.strip().upper().split())
        best_match: str | None = None
        best_score = 0.0
        for entry in self.watchlist:
            score = SequenceMatcher(None, norm, entry).ratio()
            if score > best_score:
                best_score = score
                best_match = entry
        hit = best_score >= self.threshold
        return {
            "hit": hit,
            "matched_name": best_match if hit else None,
            "score": round(best_score, 4),
        }


def onboard_customer(
    db: Session,
    *,
    user_id: UUID,
    legal_name: str,
    dob: date,
    nationality: str,
    national_id: str,
    address: str | None = None,
    provider: ScreeningProvider | None = None,
) -> tuple[Customer, dict[str, Any]]:
    if db.scalar(select(Customer).where(Customer.user_id == user_id)) is not None:
        raise HTTPException(status_code=409, detail="Customer KYC profile already exists")
    screening = (provider or LocalWatchlistScreeningProvider()).screen_name(legal_name)
    risk = "HIGH" if screening["hit"] else "LOW"
    customer = Customer(
        user_id=user_id,
        legal_name=legal_name,
        dob=dob,
        nationality=nationality.upper(),
        national_id_encrypted=encrypt_mfa_secret(national_id),
        address_encrypted=encrypt_mfa_secret(address) if address else None,
        kyc_status="PENDING",
        kyc_tier="TIER_1",
        risk_rating=risk,
        next_review_at=datetime.now(timezone.utc) + timedelta(days=90 if risk == "HIGH" else 365),
    )
    db.add(customer)
    db.flush()
    return customer, screening


def verify_customer_kyc(
    db: Session,
    *,
    customer_id: UUID,
    verifier_id: UUID,
    kyc_tier: str,
    doc_type: str,
    storage_ref: str,
    doc_sha256: str,
) -> Customer:
    cust = db.get(Customer, customer_id)
    if cust is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    if db.get(LimitProfile, kyc_tier) is None:
        raise HTTPException(status_code=422, detail=f"Unknown KYC tier: {kyc_tier}")
    db.add(
        KycDocument(
            customer_id=cust.id,
            doc_type=doc_type,
            storage_ref=storage_ref,
            sha256=doc_sha256,
            verified_by=verifier_id,
        )
    )
    cust.kyc_status = "VERIFIED"
    cust.kyc_tier = kyc_tier
    db.flush()
    return cust


def scrub_customer_pii(db: Session, customer_id: UUID) -> Customer:
    cust = db.get(Customer, customer_id)
    if cust is None:
        raise HTTPException(status_code=404, detail="Customer not found")
    if cust.legal_hold:
        raise HTTPException(status_code=409, detail="Customer is under legal hold and cannot be erased")
    cust.legal_name = f"REDACTED-{str(cust.id)[:8]}"
    cust.national_id_encrypted = encrypt_mfa_secret("REDACTED")
    cust.address_encrypted = None
    db.flush()
    return cust


def decrypt_customer_national_id(cust: Customer) -> str:
    return decrypt_mfa_secret(cust.national_id_encrypted)


def detect_aml_structuring(
    db: Session,
    *,
    threshold_cents: int = 1_000_000,
    window_hours: int = 24,
    min_count: int = 3,
) -> list[AmlCase]:
    """Detect structuring: >= min_count debits between 80% and 100% of threshold in window_hours."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=window_hours)
    lower = int(threshold_cents * 0.8)
    rows = db.execute(
        select(
            LedgerEntry.account_id,
            func.count().label("cnt"),
            func.sum(func.abs(LedgerEntry.amount)).label("total_cents"),
        )
        .where(
            LedgerEntry.amount < 0,
            func.abs(LedgerEntry.amount) >= lower,
            func.abs(LedgerEntry.amount) < threshold_cents,
            LedgerEntry.created_at >= cutoff,
        )
        .group_by(LedgerEntry.account_id)
        .having(func.count() >= min_count)
    ).all()

    cases: list[AmlCase] = []
    for account_id, cnt, total_cents in rows:
        alert = AmlAlert(
            account_id=account_id,
            scenario="STRUCTURING",
            score=85,
            details={"count": int(str(cnt or 0)), "total_cents": int(str(total_cents or 0)), "threshold_cents": threshold_cents},
            status="OPEN",
        )
        db.add(alert)
        db.flush()
        case = AmlCase(
            alert_id=alert.id,
            status="OPEN",
            due_at=datetime.now(timezone.utc) + timedelta(days=5),
            narrative=f"Detected {int(str(cnt or 0))} near-threshold transfers totaling {int(str(total_cents or 0))} minor units in {window_hours}h.",
        )
        db.add(case)
        db.flush()
        cases.append(case)
    return cases
