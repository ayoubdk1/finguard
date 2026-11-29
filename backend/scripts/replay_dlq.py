"""Replay DEAD outbox events back to PENDING for reprocessing."""

from sqlalchemy import update

from app.db.models import OutboxEvent, OutboxStatus
from app.db.session import SessionLocal


def main() -> int:
    with SessionLocal() as db:
        res = db.execute(
            update(OutboxEvent)
            .where(OutboxEvent.status == OutboxStatus.DEAD.value)
            .values(status=OutboxStatus.PENDING.value, publish_attempts=0, next_attempt_at=None, last_error=None)
        )
        db.commit()
        print(f"Requeued {res.rowcount} DEAD outbox events.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
