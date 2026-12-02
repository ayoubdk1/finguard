from __future__ import annotations

import uuid

from app.db.models import Account, LedgerEntry, Transaction, User
from app.main import app as fastapi_app
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password
from app.services.banking_ops import validate_iban


def test_p34_create_account_assigns_iban_and_transfer_by_iban(client, session) -> None:
    alice_id = uuid.uuid4()
    bob_id = uuid.uuid4()

    alice = User(
        id=alice_id,
        email=f"alice-{alice_id.hex[:6]}@test.com",
        full_name="Alice Customer",
        password_hash=hash_password("StrongPass123!"),
        role="CUSTOMER",
        status="ACTIVE",
    )
    bob = User(
        id=bob_id,
        email=f"bob-{bob_id.hex[:6]}@test.com",
        full_name="Bob Customer",
        password_hash=hash_password("StrongPass123!"),
        role="CUSTOMER",
        status="ACTIVE",
    )
    sys_src = Account(
        id=uuid.uuid4(),
        name=f"SYSTEM_SEED_{alice_id.hex[:6]}",
        account_type="SYSTEM",
        currency="TND",
    )
    session.add_all([alice, bob, sys_src])
    session.flush()

    prev_override = fastapi_app.dependency_overrides.get(get_current_user)
    try:
        # Alice creates her account
        fastapi_app.dependency_overrides[get_current_user] = lambda: alice
        r1 = client.post(
            "/accounts",
            json={"user_id": str(alice_id), "name": "Alice Checking", "currency": "TND"},
        )
        assert r1.status_code == 201
        alice_acct = r1.json()
        assert alice_acct["account_number"]
        assert validate_iban(alice_acct["account_number"])

        # Bob creates his account
        fastapi_app.dependency_overrides[get_current_user] = lambda: bob
        r2 = client.post(
            "/accounts",
            json={"user_id": str(bob_id), "name": "Bob Checking", "currency": "TND"},
        )
        assert r2.status_code == 201
        bob_acct = r2.json()
        assert validate_iban(bob_acct["account_number"])

        # Seed 50.000 TND (50000 minor units) into Alice's account
        tx = Transaction(
            id=uuid.uuid4(),
            idempotency_key=f"seed-{uuid.uuid4().hex}",
            description="Initial deposit",
            status="POSTED",
        )
        session.add(tx)
        session.flush()
        session.add_all([
            LedgerEntry(transaction_id=tx.id, account_id=sys_src.id, amount=-50_000, currency="TND"),
            LedgerEntry(
                transaction_id=tx.id,
                account_id=uuid.UUID(alice_acct["id"]),
                amount=50_000,
                currency="TND",
            ),
        ])
        session.flush()

        # Alice sees only her own account in GET /accounts
        fastapi_app.dependency_overrides[get_current_user] = lambda: alice
        visible = client.get("/accounts").json()
        assert [a["id"] for a in visible] == [alice_acct["id"]]

        # Alice transfers 10.000 TND to Bob using Bob's IBAN (no Bob UUID needed)
        tx_resp = client.post(
            "/transfers",
            headers={"Idempotency-Key": f"iban-tx-{uuid.uuid4().hex[:8]}"},
            json={
                "source_account_id": alice_acct["id"],
                "destination_account_number": bob_acct["account_number"],
                "amount_cents": 10_000,
                "description": "Invoice payment",
            },
        )
        assert tx_resp.status_code == 201
        body = tx_resp.json()
        assert body["destination_account_id"] == bob_acct["id"]
        assert body["amount_cents"] == 10_000

        # Invalid IBAN is rejected cleanly
        bad_resp = client.post(
            "/transfers",
            headers={"Idempotency-Key": f"iban-bad-{uuid.uuid4().hex[:8]}"},
            json={
                "source_account_id": alice_acct["id"],
                "destination_account_number": "TN0012345678901234567890",
                "amount_cents": 1000,
            },
        )
        assert bad_resp.status_code == 400
    finally:
        if prev_override is not None:
            fastapi_app.dependency_overrides[get_current_user] = prev_override
        else:
            fastapi_app.dependency_overrides.pop(get_current_user, None)
