from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import Account, IdempotencyKey, Notification, OutboxEvent, ProcessedEvent


def process_outbox_event_to_notifications(db: Session, event: OutboxEvent) -> int:
    """Idempotent outbox consumer creating customer notifications with no sensitive PII."""
    if db.get(ProcessedEvent, event.id) is not None:
        return 0

    created = 0
    payload = event.payload or {}
    if event.event_type == "TRANSFER_POSTED":
        src_id = payload.get("source_account_id")
        dst_id = payload.get("destination_account_id")
        amount = payload.get("amount_cents", 0)
        ccy = payload.get("currency", "")
        for acct_id_str, title, body in [
            (src_id, "Transfer sent", f"An outgoing transfer of {amount} minor units ({ccy}) was posted."),
            (dst_id, "Transfer received", f"An incoming transfer of {amount} minor units ({ccy}) was posted."),
        ]:
            if acct_id_str:
                acct = db.get(Account, UUID(str(acct_id_str)))
                if acct is not None and acct.user_id is not None:
                    db.add(Notification(user_id=acct.user_id, event_type=event.event_type, title=title, body=body))
                    created += 1
    elif event.event_type in ("HELD_TRANSFER_CREATED", "PASSWORD_CHANGED"):
        uid_str = payload.get("user_id")
        if uid_str:
            title = "Security update" if event.event_type == "PASSWORD_CHANGED" else "Transfer under review"
            body = (
                "Your account password was changed."
                if event.event_type == "PASSWORD_CHANGED"
                else "A transfer is currently under review."
            )
            db.add(Notification(user_id=UUID(str(uid_str)), event_type=event.event_type, title=title, body=body))
            created += 1

    db.add(ProcessedEvent(event_id=event.id, event_type=event.event_type))
    db.flush()
    return created


def store_idempotency_snapshot(
    db: Session,
    *,
    scope: str,
    key: str,
    request_hash: str,
    status_code: int,
    response_snapshot: dict[str, Any],
    ttl_hours: int = 24,
) -> IdempotencyKey:
    rec = IdempotencyKey(
        scope=scope,
        key=key,
        request_hash=request_hash,
        status_code=status_code,
        response_snapshot=response_snapshot,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=ttl_hours),
    )
    db.add(rec)
    db.flush()
    return rec


def lookup_idempotency_snapshot(db: Session, *, scope: str, key: str) -> IdempotencyKey | None:
    now = datetime.now(timezone.utc)
    rec = db.scalar(select(IdempotencyKey).where(IdempotencyKey.scope == scope, IdempotencyKey.key == key))
    if rec is None:
        return None
    exp = rec.expires_at if rec.expires_at.tzinfo else rec.expires_at.replace(tzinfo=timezone.utc)
    if exp <= now:
        return None
    return rec


def purge_expired_idempotency_snapshots(db: Session, now: datetime | None = None) -> int:
    cutoff = now or datetime.now(timezone.utc)
    res = db.execute(delete(IdempotencyKey).where(IdempotencyKey.expires_at <= cutoff))
    db.flush()
    return int(getattr(res, "rowcount", 0) or 0)
