import uuid
from pathlib import Path

from app.db.models import User
from app.main import app
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password
from app.security.tokens import verify_step_up_token
from app.services.ledger import EntryInput, get_balance, post_transaction


def test_p25_sca_step_up_token_bound_to_amount_and_destination(client, session, world):
    pwd = "StrongPassword#2026!"
    u = User(
        id=uuid.uuid4(),
        email=f"sca-{uuid.uuid4().hex[:6]}@example.com",
        full_name="SCA User",
        password_hash=hash_password(pwd),
        role="CUSTOMER",
        status="ACTIVE",
    )
    session.add(u)
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: u
    try:
        dest_id = world["bob"].id
        assert client.post("/auth/step-up", json={"current_password": "wrong", "amount_cents": 5000, "destination_account_id": str(dest_id)}).status_code == 401

        r = client.post("/auth/step-up", json={"current_password": pwd, "amount_cents": 5000, "destination_account_id": str(dest_id)})
        assert r.status_code == 200
        tok = r.json()["step_up_token"]

        assert verify_step_up_token(tok, expected_user_id=u.id, expected_amount_cents=5000, expected_destination_id=dest_id) is True
        assert verify_step_up_token(tok, expected_user_id=u.id, expected_amount_cents=9999, expected_destination_id=dest_id) is False
        assert verify_step_up_token(tok, expected_user_id=u.id, expected_amount_cents=5000, expected_destination_id=uuid.uuid4()) is False
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p25_scheduled_transfers_execution_cancel_and_support_role(client, session, world):
    src = world["alice"]
    dst = world["bob"]
    u = session.get(User, src.user_id)
    support = User(id=uuid.uuid4(), email=f"sup-{uuid.uuid4().hex[:6]}@example.com", full_name="Support", password_hash=hash_password("StrongPassword#2026!"), role="SUPPORT", status="ACTIVE")
    admin = User(id=uuid.uuid4(), email=f"adm-{uuid.uuid4().hex[:6]}@example.com", full_name="Admin", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    session.add_all([support, admin])
    session.commit()

    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p25:seed",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -10_000), EntryInput(src.id, 10_000)],
        description="seed",
    )

    prev = app.dependency_overrides.get(get_current_user)
    try:
        app.dependency_overrides[get_current_user] = lambda: support
        assert client.post("/transfers/scheduled", json={"source_account_id": str(src.id), "destination_account_id": str(dst.id), "amount_cents": 1000, "schedule_date": "2026-11-29"}).status_code == 403

        app.dependency_overrides[get_current_user] = lambda: u
        s1 = client.post("/transfers/scheduled", json={"source_account_id": str(src.id), "destination_account_id": str(dst.id), "amount_cents": 3000, "description": "rent", "schedule_date": "2026-11-29"})
        s2 = client.post("/transfers/scheduled", json={"source_account_id": str(src.id), "destination_account_id": str(dst.id), "amount_cents": 2000, "description": "cancel me", "schedule_date": "2026-11-29"})
        assert s1.status_code == 201 and s2.status_code == 201
        assert client.post(f"/transfers/scheduled/{s2.json()['id']}/cancel").status_code == 200
        assert client.post(f"/transfers/scheduled/{s2.json()['id']}/cancel").status_code == 409

        app.dependency_overrides[get_current_user] = lambda: admin
        run = client.post("/admin/transfers/scheduled/run?run_date=2026-11-29")
        assert run.status_code == 200 and run.json()["executed"] >= 1
        assert get_balance(session, src.id) == 7_000
        assert get_balance(session, dst.id) == 3_000
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p25_architecture_and_adrs_doc_present():
    doc = Path(__file__).resolve().parents[2] / "docs" / "architecture-and-adrs.md"
    assert doc.exists()
    txt = doc.read_text(encoding="utf-8")
    assert "ADR-001" in txt and "mermaid" in txt
