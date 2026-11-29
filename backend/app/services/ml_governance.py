import math
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db.models import FraudThreshold, ModelRegistry


def register_model_version(
    db: Session,
    *,
    version: str,
    sha256: str,
    metrics: dict[str, Any],
    status: str = "CANDIDATE",
) -> ModelRegistry:
    if db.get(ModelRegistry, version) is not None:
        raise HTTPException(status_code=409, detail=f"Model version {version} already registered")
    rec = ModelRegistry(version=version, sha256=sha256, metrics=metrics, status=status)
    db.add(rec)
    db.flush()
    return rec


def deploy_model_version(db: Session, *, version: str, approver_id: UUID) -> ModelRegistry:
    target = db.get(ModelRegistry, version)
    if target is None:
        raise HTTPException(status_code=404, detail="Model version not found")
    db.execute(
        update(ModelRegistry)
        .where(ModelRegistry.status == "DEPLOYED")
        .values(status="ROLLED_BACK")
    )
    target.status = "DEPLOYED"
    target.approved_by = approver_id
    target.deployed_at = datetime.now(timezone.utc)
    db.flush()
    return target


def get_active_fraud_thresholds(db: Session) -> FraudThreshold | None:
    return db.scalar(select(FraudThreshold).where(FraudThreshold.active.is_(True)).limit(1))


def compute_psi(expected_probs: list[float], actual_probs: list[float], eps: float = 1e-6) -> float:
    """Compute Population Stability Index (PSI) between baseline and recent score distributions."""
    if len(expected_probs) != len(actual_probs) or not expected_probs:
        raise ValueError("expected_probs and actual_probs must be non-empty lists of equal length")
    psi = 0.0
    for exp_p, act_p in zip(expected_probs, actual_probs, strict=True):
        e = max(exp_p, eps)
        a = max(act_p, eps)
        psi += (a - e) * math.log(a / e)
    return round(psi, 6)
