"""Redpanda integration for FinGuard's transactional outbox with max-attempts, backoff, and DEAD state."""

import json
import logging
import os
import uuid
from datetime import datetime, timedelta, timezone

from confluent_kafka import Producer
from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.tracing import (
    extract_trace_headers,
    get_tracer,
    inject_trace_headers,
    record_span_exception,
    span_id_ctx,
    trace_id_ctx,
)
from app.db.models import OutboxEvent, OutboxStatus, ProcessedEvent
from app.db.session import SessionLocal
from app.services.resilience import (
    CircuitBreaker,
    calculate_backoff_delay,
    retry_with_backoff,
)

logger = logging.getLogger("finguard.outbox")

TOPIC = "finguard.transfers.posted.v1"
DLQ_TOPIC = "finguard.transfers.posted.dlq.v1"
BROKER = os.getenv("KAFKA_BOOTSTRAP_SERVERS", "127.0.0.1:19092")
DEFAULT_MAX_ATTEMPTS = int(os.getenv("FINGUARD_OUTBOX_MAX_ATTEMPTS", "5"))

kafka_circuit_breaker = CircuitBreaker(
    name="redpanda-broker",
    failure_threshold=3,
    recovery_timeout_seconds=15.0,
)


def new_producer():
    return Producer({
        "bootstrap.servers": BROKER,
        "enable.idempotence": True,
        "acks": "all",
        "message.timeout.ms": 15000,
    })


def send_json(producer, topic: str, key: str, body: dict) -> None:
    """Return only after broker delivery acknowledgement; raise on failed delivery."""
    reports = []
    producer.produce(
        topic=topic,
        key=key.encode("utf-8"),
        value=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        on_delivery=lambda err, msg: reports.append(err),
    )
    remaining = producer.flush(20)
    if remaining != 0 or not reports or reports[-1] is not None:
        raise RuntimeError(f"Kafka delivery failed: remaining={remaining}, reports={reports}")


def make_envelope(event: OutboxEvent) -> dict:
    created = event.created_at or datetime.now(timezone.utc)
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    return {
        "event_id": str(event.id),
        "event_type": event.event_type,
        "event_version": event.event_version,
        "occurred_at": created.astimezone(timezone.utc).isoformat(),
        "correlation_id": str(event.correlation_id),
        "trace_headers": inject_trace_headers(),
        "payload": event.payload,
    }


def publish_batch(
    producer,
    session_factory=SessionLocal,
    batch_size: int = 10,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    base_backoff_seconds: float = 0.0,
    jitter_ratio: float = 0.2,
    use_circuit_breaker: bool = False,
) -> int:
    """Claim, publish without holding DB locks across Kafka I/O, and finalize status."""
    published = 0
    for _ in range(batch_size):
        now = datetime.now(timezone.utc)
        with session_factory() as db:
            with db.begin():
                event = db.scalar(
                    select(OutboxEvent)
                    .where(
                        OutboxEvent.published_at.is_(None),
                        OutboxEvent.status == OutboxStatus.PENDING.value,
                        OutboxEvent.event_type == "TransferPosted",
                        or_(OutboxEvent.next_attempt_at.is_(None), OutboxEvent.next_attempt_at <= now),
                    )
                    .order_by(OutboxEvent.created_at, OutboxEvent.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
                if event is None:
                    return published
                event.publish_attempts += 1
                event.next_attempt_at = now + timedelta(seconds=30)
                event_id, attempts, envelope, key_str = event.id, event.publish_attempts, make_envelope(event), str(event.aggregate_id)

        failure = None
        def _deliver(k=key_str, e=envelope):
            send_json(producer, TOPIC, k, e)
        try:
            if use_circuit_breaker:
                kafka_circuit_breaker.call(lambda: retry_with_backoff(_deliver, max_attempts=2, base_delay_seconds=0.05, max_delay_seconds=0.2, jitter_ratio=jitter_ratio))
            else:
                _deliver()
        except Exception as exc:
            failure = exc
            logger.warning("Outbox event %s delivery attempt failed: %s", event_id, exc)

        fin_now = datetime.now(timezone.utc)
        with session_factory() as db:
            with db.begin():
                claimed = db.get(OutboxEvent, event_id)
                if claimed is not None:
                    if failure is None:
                        claimed.published_at = fin_now
                        claimed.status = OutboxStatus.PUBLISHED.value
                        claimed.last_error = None
                        claimed.next_attempt_at = None
                        published += 1
                    else:
                        claimed.last_error = str(failure)[:500]
                        if attempts >= max_attempts:
                            claimed.status = OutboxStatus.DEAD.value
                            claimed.next_attempt_at = None
                            logger.error(f"OutboxEvent {event_id} reached max_attempts={max_attempts}; marked DEAD: {failure}")
                        elif base_backoff_seconds > 0:
                            delay = calculate_backoff_delay(attempts, base_delay_seconds=base_backoff_seconds, max_delay_seconds=60.0, jitter_ratio=jitter_ratio)
                            claimed.next_attempt_at = fin_now + timedelta(seconds=delay)
                        else:
                            claimed.next_attempt_at = None
        if failure is not None:
            logger.warning(f"Publish failed; will retry later: {failure}")
            break
    return published

def validate_transfer_event(envelope: dict) -> uuid.UUID:
    """Validate the v1 public event contract, returning its unique event ID."""
    if not isinstance(envelope, dict):
        raise ValueError("Event must be a JSON object")
    if envelope.get("event_type") != "TransferPosted" or envelope.get("event_version") != 1:
        raise ValueError("Unsupported event type/version")
    try:
        event_id = uuid.UUID(str(envelope["event_id"]))
        uuid.UUID(str(envelope["correlation_id"]))
        payload = envelope["payload"]
        uuid.UUID(str(payload["transaction_id"]))
        source = uuid.UUID(str(payload["source_account_id"]))
        destination = uuid.UUID(str(payload["destination_account_id"]))
        amount = payload["amount_cents"]
        currency = payload["currency"]
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError(f"Invalid transfer event structure: {exc}") from exc

    if source == destination:
        raise ValueError("Source and destination must differ")
    if type(amount) is not int or amount <= 0:
        raise ValueError("amount_cents must be a positive integer")
    if not isinstance(currency, str) or len(currency) != 3 or not currency.isalpha():
        raise ValueError("currency must be a 3-letter code")
    return event_id


def record_processed_event(db: Session, envelope: dict) -> bool:
    """Record event id once with distributed trace correlation. Caller must commit DB before Kafka offset."""
    extracted = extract_trace_headers(envelope.get("trace_headers") if isinstance(envelope, dict) else None)
    t_tok = trace_id_ctx.set(extracted[0]) if extracted else None
    s_tok = span_id_ctx.set(extracted[1]) if extracted else None
    tracer = get_tracer("finguard.consumer")
    try:
        with tracer.start_as_current_span("redpanda.consume TransferPosted") as span:
            if extracted:
                span.set_attribute("finguard.trace_id", extracted[0])
                span.set_attribute("finguard.parent_span_id", extracted[1])
            try:
                event_id = validate_transfer_event(envelope)
                span.set_attribute("finguard.event_type", "TransferPosted")
                statement = (
                    pg_insert(ProcessedEvent)
                    .values(event_id=event_id, event_type="TransferPosted")
                    .on_conflict_do_nothing(index_elements=["event_id"])
                    .returning(ProcessedEvent.event_id)
                )
                return db.scalar(statement) is not None
            except Exception as exc:
                record_span_exception(span, exc)
                raise
    finally:
        if s_tok is not None:
            span_id_ctx.reset(s_tok)
        if t_tok is not None:
            trace_id_ctx.reset(t_tok)
