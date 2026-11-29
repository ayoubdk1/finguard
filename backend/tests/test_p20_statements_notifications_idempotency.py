import uuid
from pathlib import Path

from app.db.models import OutboxEvent, User
from app.main import app
from app.security.dependencies import get_current_user
from app.services.ledger import EntryInput, post_transaction
from app.services.notifications import (
    lookup_idempotency_snapshot,
    process_outbox_event_to_notifications,
    purge_expired_idempotency_snapshots,
    store_idempotency_snapshot,
)


def test_p20_statement_csv_export_and_balance_identity(client, session, world):
    src = world["alice"]
    dst = world["bob"]
    u = session.get(User, src.user_id)
    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p20:s1",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -10_000), EntryInput(src.id, 10_000)],
        description="opening seed",
    )
    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p20:s2",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(src.id, -2_500), EntryInput(dst.id, 2_500)],
        description="payment",
    )

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: u
    try:
        r_csv = client.get(f"/accounts/{src.id}/statement?format=csv")
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.headers["content-type"]
        assert int(r_csv.headers["X-Opening-Balance-Cents"]) == 0
        assert int(r_csv.headers["X-Closing-Balance-Cents"]) == 7_500
        lines = r_csv.text.strip().splitlines()
        assert lines[0].startswith("entry_id,transaction_id,")
        assert len(lines) == 3
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p20_notifications_consumer_idempotency_and_endpoints(client, session, world):
    src = world["alice"]
    dst = world["bob"]
    u = session.get(User, src.user_id)

    evt = OutboxEvent(
        aggregate_id=src.id,
        correlation_id=uuid.uuid4(),
        event_type="TRANSFER_POSTED",
        payload={"source_account_id": str(src.id), "destination_account_id": str(dst.id), "amount_cents": 1500, "currency": "USD"},
    )
    evt_pwd = OutboxEvent(
        aggregate_id=u.id,
        correlation_id=uuid.uuid4(),
        event_type="PASSWORD_CHANGED",
        payload={"user_id": str(u.id)},
    )
    session.add_all([evt, evt_pwd])
    session.flush()

    assert process_outbox_event_to_notifications(session, evt) == 2
    assert process_outbox_event_to_notifications(session, evt) == 0
    assert process_outbox_event_to_notifications(session, evt_pwd) == 1
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: u
    try:
        listed = client.get("/notifications")
        assert listed.status_code == 200
        items = listed.json()
        assert len(items) >= 2
        nid = items[0]["id"]
        r_read = client.post(f"/notifications/{nid}/read")
        assert r_read.status_code == 200 and r_read.json()["read_at"] is not None
        assert client.post(f"/notifications/{uuid.uuid4()}/read").status_code == 404
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p20_idempotency_snapshot_store_and_prometheus_alerts(session):
    scope = f"test:{uuid.uuid4().hex[:6]}"
    key = str(uuid.uuid4())
    store_idempotency_snapshot(
        session,
        scope=scope,
        key=key,
        request_hash="abc123",
        status_code=201,
        response_snapshot={"ok": True},
        ttl_hours=1,
    )
    found = lookup_idempotency_snapshot(session, scope=scope, key=key)
    assert found is not None and found.response_snapshot == {"ok": True}

    exp_key = str(uuid.uuid4())
    store_idempotency_snapshot(
        session,
        scope=scope,
        key=exp_key,
        request_hash="exp",
        status_code=200,
        response_snapshot={"expired": True},
        ttl_hours=-1,
    )
    assert lookup_idempotency_snapshot(session, scope=scope, key=exp_key) is None
    assert purge_expired_idempotency_snapshots(session) >= 1

    alerts_file = Path(__file__).resolve().parents[2] / "monitoring" / "prometheus" / "alerts.yml"
    assert alerts_file.exists() and "OutboxDeadEvents" in alerts_file.read_text(encoding="utf-8")
