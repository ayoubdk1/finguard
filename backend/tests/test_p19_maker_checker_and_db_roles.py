import uuid
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.models import User
from app.main import app
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password
from app.services.ledger import EntryInput, get_balance, post_transaction


def test_p19_maker_checker_deposit_status_role_and_four_eyes(client, session, world):
    admin1 = User(id=uuid.uuid4(), email=f"mc1-{uuid.uuid4().hex[:6]}@example.com", full_name="Maker", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    admin2 = User(id=uuid.uuid4(), email=f"mc2-{uuid.uuid4().hex[:6]}@example.com", full_name="Checker", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    target = User(id=uuid.uuid4(), email=f"mct-{uuid.uuid4().hex[:6]}@example.com", full_name="Target", password_hash=hash_password("StrongPassword#2026!"), role="CUSTOMER", status="ACTIVE", mfa_enabled=True)
    session.add_all([admin1, admin2, target])
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    try:
        # 1. Maker creates MANUAL_DEPOSIT change request
        app.dependency_overrides[get_current_user] = lambda: admin1
        r_cr = client.post(
            "/admin/change-requests",
            json={"type": "MANUAL_DEPOSIT", "payload": {"account_id": str(world["alice"].id), "amount_cents": 15_000, "description": "approved wire"}},
        )
        assert r_cr.status_code == 201
        cr_id = r_cr.json()["id"]

        # Self-approval blocked (four-eyes)
        assert client.post(f"/admin/change-requests/{cr_id}/approve").status_code == 409

        # Checker approves -> deposit is posted atomically
        app.dependency_overrides[get_current_user] = lambda: admin2
        r_ok = client.post(f"/admin/change-requests/{cr_id}/approve")
        assert r_ok.status_code == 200
        assert get_balance(session, world["alice"].id) == 15_000

        # 2. ACCOUNT_STATUS change request (FREEZE)
        app.dependency_overrides[get_current_user] = lambda: admin1
        r_st = client.post(
            "/admin/change-requests",
            json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(world["bob"].id), "status": "FROZEN", "reason": "compliance"}},
        )
        assert r_st.status_code == 201
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{r_st.json()['id']}/approve").status_code == 200

        # 3. MFA_RESET change request
        app.dependency_overrides[get_current_user] = lambda: admin1
        r_mfa = client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {"user_id": str(target.id)}})
        assert r_mfa.status_code == 201
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{r_mfa.json()['id']}/approve").status_code == 200
        session.refresh(target)
        assert target.mfa_enabled is False

        # 4. DB CHECK constraint blocks approved_by == requested_by even on direct SQL
        with pytest.raises(IntegrityError):
            session.execute(
                text(
                    "INSERT INTO change_requests (id, type, payload, requested_by, approved_by, status, expires_at) "
                    "VALUES (:id, 'MFA_RESET', '{}'::jsonb, :u, :u, 'APPROVED', NOW() + interval '1 hour')"
                ),
                {"id": uuid.uuid4(), "u": admin1.id},
            )
        session.rollback()
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p19_finguard_app_role_cannot_update_or_delete_ledger(session, world):
    root = Path(__file__).resolve().parents[2]
    roles_sql = (root / "infra" / "db" / "roles.sql").read_text(encoding="utf-8")
    session.execute(text(roles_sql))

    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p19:role",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -1000), EntryInput(world["alice"].id, 1000)],
        description="role test",
    )

    session.execute(text("SET LOCAL ROLE finguard_app"))
    with pytest.raises(DBAPIError, match="permission denied"):
        session.execute(text("UPDATE ledger_entries SET amount = 0"))
    session.rollback()

    session.execute(text(roles_sql))
    session.execute(text("SET LOCAL ROLE finguard_app"))
    with pytest.raises(DBAPIError, match="permission denied"):
        session.execute(text("DELETE FROM audit_log"))
    session.rollback()
