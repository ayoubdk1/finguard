import uuid
from app.main import app
from app.db.models import Account, AccountType, FraudAlert, User
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password


def test_account_freeze_unfreeze_and_close_lifecycle(client, session, world):
    admin1 = User(id=uuid.uuid4(), email=f"p9a1-{uuid.uuid4().hex[:6]}@example.com", full_name="A1", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    admin2 = User(id=uuid.uuid4(), email=f"p9a2-{uuid.uuid4().hex[:6]}@example.com", full_name="A2", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    session.add_all([admin1, admin2])
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: admin1
    try:
        # Cannot close directly (requires four-eyes)
        assert client.post("/deposits", headers={"Idempotency-Key": f"d-{uuid.uuid4()}"}, json={"account_id": str(world["alice"].id), "amount_cents": 10_000}).status_code == 201
        assert client.patch(f"/accounts/{world['alice'].id}/status", json={"status": "CLOSED"}).status_code == 409

        # Emergency freeze requires mandatory reason
        assert client.patch(f"/accounts/{world['alice'].id}/status", json={"status": "FROZEN"}).status_code == 422

        # Emergency freeze with reason -> blocks deposit and transfer + creates FraudAlert for post-hoc review
        fr = client.patch(f"/accounts/{world['alice'].id}/status", json={"status": "FROZEN", "reason": "Suspected account takeover"})
        assert fr.status_code == 200 and fr.json()["status"] == "FROZEN"
        alert = session.query(FraudAlert).filter(FraudAlert.account_id == world["alice"].id).first()
        assert alert is not None and "EMERGENCY_ACCOUNT_FREEZE" in alert.reasons
        assert client.post("/deposits", headers={"Idempotency-Key": f"d2-{uuid.uuid4()}"}, json={"account_id": str(world["alice"].id), "amount_cents": 1_000}).status_code == 403
        assert client.post("/transfers", headers={"Idempotency-Key": f"t1-{uuid.uuid4()}"}, json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 1_000}).status_code == 403

        # Direct unfreeze blocked -> must go through maker-checker
        assert client.patch(f"/accounts/{world['alice'].id}/status", json={"status": "ACTIVE"}).status_code == 409
        cr_unfreeze = client.post(
            "/admin/change-requests",
            json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(world["alice"].id), "status": "ACTIVE", "reason": "Verified owner"}},
        )
        assert cr_unfreeze.status_code == 201
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{cr_unfreeze.json()['id']}/approve").status_code == 200
        assert client.post("/transfers", headers={"Idempotency-Key": f"t2-{uuid.uuid4()}"}, json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 1_000}).status_code == 201

        # Close zero-balance account via maker-checker -> cannot reopen
        empty = Account(user_id=world["alice"].user_id, name="Empty", account_type=AccountType.CUSTOMER, currency="USD")
        session.add(empty)
        session.commit()
        assert client.patch(f"/accounts/{empty.id}/status", json={"status": "CLOSED"}).status_code == 409
        app.dependency_overrides[get_current_user] = lambda: admin1
        cr_close = client.post(
            "/admin/change-requests",
            json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(empty.id), "status": "CLOSED", "reason": "Customer closed"}},
        )
        assert cr_close.status_code == 201
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{cr_close.json()['id']}/approve").status_code == 200
        assert client.patch(f"/accounts/{empty.id}/status", json={"status": "ACTIVE"}).status_code == 409
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_customer_cannot_change_account_status(client, world):
    cust = User(id=uuid.uuid4(), email=f"c-{uuid.uuid4().hex[:6]}@example.com", full_name="Cust", role="CUSTOMER", status="ACTIVE")
    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: cust
    try:
        assert client.patch(f"/accounts/{world['alice'].id}/status", json={"status": "FROZEN", "reason": "test"}).status_code == 403
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev
