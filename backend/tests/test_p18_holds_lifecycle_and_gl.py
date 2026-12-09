import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.models import User
from app.main import app
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password
from app.services.ledger import (
    EntryInput,
    InvalidTransaction,
    compute_trial_balance,
    get_available_balance,
    get_balance,
    post_transaction,
)


def test_p18_held_transfer_reserves_funds_blocks_overspend_and_captures_once(client, session, world):
    src = world["alice"]
    dst = world["bob"]
    funding = world["funding"]
    alice_user = session.get(User, src.user_id)
    analyst = User(id=uuid.uuid4(), email=f"an-{uuid.uuid4().hex[:6]}@example.com", full_name="Analyst", password_hash=hash_password("StrongPassword#2026!"), role="FRAUD_ANALYST", status="ACTIVE")
    session.add(analyst)
    session.commit()

    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p18:seed",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(funding.id, -10_000), EntryInput(src.id, 10_000)],
        description="seed 100 USD",
    )

    prev = app.dependency_overrides.get(get_current_user)
    try:
        app.dependency_overrides[get_current_user] = lambda: alice_user
        r_hold = client.post(
            "/transfers/held",
            json={"source_account_id": str(src.id), "destination_account_id": str(dst.id), "amount_cents": 7_000, "description": "held 70"},
        )
        assert r_hold.status_code == 202
        held_id = r_hold.json()["held_transfer_id"]

        bal = client.get(f"/accounts/{src.id}/balance").json()
        assert bal["ledger_balance_cents"] == 10_000
        assert bal["holds_total_cents"] == 7_000
        assert bal["available_balance_cents"] == 3_000

        r_over = client.post(
            "/transfers",
            headers={"Idempotency-Key": str(uuid.uuid4())},
            json={"source_account_id": str(src.id), "destination_account_id": str(dst.id), "amount_cents": 4_000, "description": "overspend"},
        )
        assert r_over.status_code == 409

        app.dependency_overrides[get_current_user] = lambda: analyst
        r_app = client.post(f"/transfers/held/{held_id}/approve")
        assert r_app.status_code == 200
        assert get_balance(session, src.id) == 3_000
        assert get_available_balance(session, src.id) == 3_000
        assert get_balance(session, dst.id) == 7_000

        assert client.post(f"/transfers/held/{held_id}/approve").status_code == 409
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p18_account_lifecycle_frozen_and_closed_db_trigger(client, session, world):
    src = world["alice"]
    dst = world["bob"]
    funding = world["funding"]

    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p18:seed2",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(funding.id, -5_000), EntryInput(src.id, 5_000)],
        description="seed",
    )

    assert client.patch(f"/accounts/{src.id}/status", json={"status": "FROZEN", "reason": "fraud review"}).status_code == 200
    with pytest.raises(InvalidTransaction, match="FROZEN"):
        post_transaction(
            session=session,
            idempotency_key=str(uuid.uuid4()),
            idempotency_scope="p18:frozen",
            request_hash=uuid.uuid4().hex,
            entries=[EntryInput(src.id, -1_000), EntryInput(dst.id, 1_000)],
            description="blocked debit",
        )

    assert client.patch(f"/accounts/{dst.id}/status", json={"status": "CLOSED", "reason": "customer request"}).status_code == 409
    dst.status = "CLOSED"
    session.commit()
    tx_id = uuid.uuid4()
    session.execute(
        text("INSERT INTO transactions (id, idempotency_scope, idempotency_key, description, status) VALUES (:id, 't', :k, 'raw', 'POSTED')"),
        {"id": tx_id, "k": str(tx_id)},
    )
    with pytest.raises(DBAPIError, match="CLOSED"):
        session.execute(
            text("INSERT INTO ledger_entries (transaction_id, account_id, amount, currency) VALUES (:tid, :aid, 100, 'USD')"),
            {"tid": tx_id, "aid": dst.id},
        )
    session.rollback()


def test_p18_trial_balance_balanced_per_currency(session, world):
    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p18:tb1",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -25_000), EntryInput(world["alice"].id, 25_000)],
        description="tb seed",
    )
    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p18:tb2",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["alice"].id, -5_000), EntryInput(world["bob"].id, 5_000)],
        description="tb xfer",
    )
    report = compute_trial_balance(session)
    assert "USD" in report
    assert report["USD"]["balanced"] is True
    assert report["USD"]["difference"] == 0
