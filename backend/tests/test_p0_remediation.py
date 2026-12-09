import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db.models import AuditLog, ChangeRequest, FraudAlert, User
from app.main import app
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password
from app.services.ledger import AccountNotFound, EntryInput, get_system_account, post_transaction


def test_p0_1_get_system_account_raises_when_missing(session):
    with pytest.raises(AccountNotFound):
        get_system_account(session, "SYSTEM_NONEXISTENT", "USD")


def test_p0_2_direct_deposit_capped_and_disabled_in_production(client, world, monkeypatch):
    # 10^15 rejected by schema cap
    r_huge = client.post(
        "/deposits",
        headers={"Idempotency-Key": f"huge-{uuid.uuid4()}"},
        json={"account_id": str(world["alice"].id), "amount_cents": 10**15},
    )
    assert r_huge.status_code == 422

    # Blocked completely in production
    monkeypatch.setenv("FINGUARD_ENV", "production")
    r_prod = client.post(
        "/deposits",
        headers={"Idempotency-Key": f"prod-{uuid.uuid4()}"},
        json={"account_id": str(world["alice"].id), "amount_cents": 1000},
    )
    assert r_prod.status_code == 403


def test_p0_3_legacy_approval_endpoints_removed(client, world):
    assert client.post("/deposits/request", json={"account_id": str(world["alice"].id), "amount_cents": 1000}).status_code == 404
    assert client.post(f"/deposits/{uuid.uuid4()}/approve").status_code == 404
    assert client.get("/admin/approvals").status_code == 404
    assert client.post(f"/admin/approvals/role-change?user_id={uuid.uuid4()}&new_role=ADMIN").status_code == 404


def test_p0_4_admin_user_patch_requires_four_eyes_except_customer_suspend(client, session):
    admin1 = User(id=uuid.uuid4(), email=f"p0a1-{uuid.uuid4().hex[:6]}@example.com", full_name="A1", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    admin2 = User(id=uuid.uuid4(), email=f"p0a2-{uuid.uuid4().hex[:6]}@example.com", full_name="A2", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    cust = User(id=uuid.uuid4(), email=f"p0c-{uuid.uuid4().hex[:6]}@example.com", full_name="Cust", password_hash=hash_password("StrongPassword#2026!"), role="CUSTOMER", status="ACTIVE")
    session.add_all([admin1, admin2, cust])
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: admin1
    try:
        # Cannot disable another admin or change any role alone
        assert client.patch(f"/admin/users/{admin2.id}", json={"status": "DISABLED"}).status_code == 409
        assert client.patch(f"/admin/users/{cust.id}", json={"role": "FRAUD_ANALYST"}).status_code == 409

        # Emergency customer suspension allowed + audited
        r_susp = client.patch(f"/admin/users/{cust.id}", json={"status": "SUSPENDED"})
        assert r_susp.status_code == 200
        assert session.query(AuditLog).filter(AuditLog.action == "USER_STATUS_CHANGED", AuditLog.resource_id == str(cust.id)).count() >= 1

        # Admin status change via USER_STATUS ChangeRequest works with four-eyes
        cr = client.post("/admin/change-requests", json={"type": "USER_STATUS", "payload": {"user_id": str(admin2.id), "status": "SUSPENDED", "reason": "rotation"}})
        assert cr.status_code == 201
        app.dependency_overrides[get_current_user] = lambda: admin2
        # Admin2 approves (wait: admin2 is approving their own suspension, which is allowed by four-eyes since admin1 requested)
        assert client.post(f"/admin/change-requests/{cr.json()['id']}/approve").status_code == 200
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p0_5_account_freeze_reason_alert_and_unfreeze_approval(client, session, world):
    assert client.patch(f"/accounts/{world['alice'].id}/status", json={"status": "FROZEN", "reason": "x"}).status_code == 422
    r_fr = client.patch(f"/accounts/{world['alice'].id}/status", json={"status": "FROZEN", "reason": "Fraud ring"})
    assert r_fr.status_code == 200
    assert session.query(FraudAlert).filter(FraudAlert.account_id == world["alice"].id).count() >= 1
    assert client.patch(f"/accounts/{world['alice'].id}/status", json={"status": "ACTIVE"}).status_code == 409


def test_p0_6_change_request_payload_validation_and_ttl_bounds(client, session):
    admin1 = User(id=uuid.uuid4(), email=f"p06a1-{uuid.uuid4().hex[:6]}@example.com", full_name="A1", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    admin2 = User(id=uuid.uuid4(), email=f"p06a2-{uuid.uuid4().hex[:6]}@example.com", full_name="A2", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    session.add_all([admin1, admin2])
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: admin1
    try:
        # Empty payload & ttl_hours out of bounds rejected with 422 (never 500)
        assert client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {}}).status_code == 422
        assert client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {"user_id": str(admin2.id)}, "ttl_hours": -5}).status_code == 422
        assert client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {"user_id": str(admin2.id)}, "ttl_hours": 10**9}).status_code == 422

        # Legacy malformed DB row returns 422 on approve, never 500 KeyError
        bad_cr = ChangeRequest(
            type="ROLE_CHANGE",
            payload={},
            requested_by=admin1.id,
            status="PENDING",
            expires_at=datetime.now(timezone.utc) + timedelta(hours=2),
        )
        session.add(bad_cr)
        session.commit()
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{bad_cr.id}/approve").status_code == 422
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p0_7_step_up_validation_lockout_and_single_use_consumption(client, session, world, monkeypatch):
    pwd = "StrongPassword#2026!"
    u = session.get(User, world["alice"].user_id)
    u.password_hash = hash_password(pwd)
    u.role = "CUSTOMER"
    u.status = "ACTIVE"
    session.commit()

    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p0:seed",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -500_000), EntryInput(world["alice"].id, 500_000)],
        description="seed",
    )

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: u
    try:
        # Malformed input returns 422 instead of 500
        assert client.post("/auth/step-up", json={"current_password": pwd, "amount_cents": "bad", "destination_account_id": "not-a-uuid"}).status_code == 422

        # Lower threshold to test SCA enforcement & single-use consumption
        monkeypatch.setenv("FINGUARD_SCA_THRESHOLD_CENTS", "10000")
        r_no_tok = client.post(
            "/transfers",
            headers={"Idempotency-Key": f"sca-no-{uuid.uuid4()}"},
            json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 20_000},
        )
        assert r_no_tok.status_code == 403

        r_step = client.post(
            "/auth/step-up",
            json={"current_password": pwd, "amount_cents": 20_000, "destination_account_id": str(world["bob"].id)},
        )
        assert r_step.status_code == 200
        tok = r_step.json()["step_up_token"]

        # First use succeeds
        r_ok = client.post(
            "/transfers",
            headers={"Idempotency-Key": f"sca-ok-{uuid.uuid4()}", "X-Step-Up-Token": tok},
            json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 20_000},
        )
        assert r_ok.status_code == 201

        # Replay of same step-up token is rejected
        r_replay = client.post(
            "/transfers",
            headers={"Idempotency-Key": f"sca-rep-{uuid.uuid4()}", "X-Step-Up-Token": tok},
            json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 20_000},
        )
        assert r_replay.status_code == 403

        # 5 failed attempts trigger lockout (423) or rate limit (429)
        monkeypatch.setenv("FINGUARD_STEP_UP_RATE_LIMIT_MAX", "20")
        for _ in range(5):
            r_bad = client.post(
                "/auth/step-up",
                json={"current_password": "WrongPassword!", "amount_cents": 1000, "destination_account_id": str(world["bob"].id)},
            )
            assert r_bad.status_code == 401
        r_locked = client.post(
            "/auth/step-up",
            json={"current_password": pwd, "amount_cents": 1000, "destination_account_id": str(world["bob"].id)},
        )
        assert r_locked.status_code == 423
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev
