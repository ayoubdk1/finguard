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


def test_p19_maker_checker_and_held_transfer_branch_coverage(client, session, world):
    from datetime import datetime, timedelta, timezone
    from app.db.models import Account, ChangeRequest
    from app.services.audit import record_audit_event, verify_audit_log_chain
    from app.services.ledger import InvalidTransaction, create_balance_hold

    admin1 = User(id=uuid.uuid4(), email=f"b1-{uuid.uuid4().hex[:6]}@example.com", full_name="B1", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    admin2 = User(id=uuid.uuid4(), email=f"b2-{uuid.uuid4().hex[:6]}@example.com", full_name="B2", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    cust = session.get(User, world["alice"].user_id)
    session.add_all([admin1, admin2])
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    try:
        # Customer forbidden on change-requests
        app.dependency_overrides[get_current_user] = lambda: cust
        assert client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {}}).status_code == 403
        assert client.get("/admin/change-requests").status_code == 403
        assert client.post(f"/admin/change-requests/{uuid.uuid4()}/approve").status_code == 403
        assert client.post(f"/admin/change-requests/{uuid.uuid4()}/reject").status_code == 403

        # Unsupported type & 404s
        app.dependency_overrides[get_current_user] = lambda: admin1
        assert client.post("/admin/change-requests", json={"type": "UNKNOWN", "payload": {}}).status_code == 422
        assert client.post(f"/admin/change-requests/{uuid.uuid4()}/approve").status_code == 404
        assert client.post(f"/admin/change-requests/{uuid.uuid4()}/reject").status_code == 404

        # ROLE_CHANGE invalid role, missing user, and valid approval
        r_bad_role = client.post("/admin/change-requests", json={"type": "ROLE_CHANGE", "payload": {"user_id": str(cust.id), "role": "SUPER"}})
        r_missing_u = client.post("/admin/change-requests", json={"type": "ROLE_CHANGE", "payload": {"user_id": str(uuid.uuid4()), "role": "AUDITOR"}})
        r_ok_role = client.post("/admin/change-requests", json={"type": "ROLE_CHANGE", "payload": {"user_id": str(cust.id), "role": "AUDITOR"}})
        r_rej = client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {"user_id": str(cust.id)}})

        # List with filter
        listed = client.get("/admin/change-requests?status_filter=PENDING")
        assert listed.status_code == 200 and len(listed.json()) >= 4

        # Self-reject blocked
        assert client.post(f"/admin/change-requests/{r_rej.json()['id']}/reject").status_code == 409

        # Checker processes them
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{r_bad_role.json()['id']}/approve").status_code == 422
        assert client.post(f"/admin/change-requests/{r_missing_u.json()['id']}/approve").status_code == 404
        assert client.post(f"/admin/change-requests/{r_ok_role.json()['id']}/approve").status_code == 200
        assert client.post(f"/admin/change-requests/{r_ok_role.json()['id']}/approve").status_code == 409
        assert client.post(f"/admin/change-requests/{r_rej.json()['id']}/reject").status_code == 200
        assert client.post(f"/admin/change-requests/{r_rej.json()['id']}/reject").status_code == 409

        # Expired change request
        exp_cr = ChangeRequest(type="MFA_RESET", payload={"user_id": str(cust.id)}, requested_by=admin1.id, status="PENDING", expires_at=datetime.now(timezone.utc) - timedelta(hours=1))
        session.add(exp_cr)
        session.commit()
        assert client.post(f"/admin/change-requests/{exp_cr.id}/approve").status_code == 409

        # ACCOUNT_STATUS invalid status, missing account, system account
        app.dependency_overrides[get_current_user] = lambda: admin1
        r_as1 = client.post("/admin/change-requests", json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(world["alice"].id), "status": "BOGUS"}})
        r_as2 = client.post("/admin/change-requests", json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(uuid.uuid4()), "status": "FROZEN"}})
        r_as3 = client.post("/admin/change-requests", json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(world["funding"].id), "status": "FROZEN"}})
        r_dep_bad = client.post("/admin/change-requests", json={"type": "MANUAL_DEPOSIT", "payload": {"account_id": str(world["alice"].id), "amount_cents": -5}})
        r_dep_404 = client.post("/admin/change-requests", json={"type": "MANUAL_DEPOSIT", "payload": {"account_id": str(uuid.uuid4()), "amount_cents": 100}})
        r_mfa_404 = client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {"user_id": str(uuid.uuid4())}})
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{r_as1.json()['id']}/approve").status_code == 422
        assert client.post(f"/admin/change-requests/{r_as2.json()['id']}/approve").status_code == 404
        assert client.post(f"/admin/change-requests/{r_as3.json()['id']}/approve").status_code == 400
        assert client.post(f"/admin/change-requests/{r_dep_bad.json()['id']}/approve").status_code == 422
        assert client.post(f"/admin/change-requests/{r_dep_404.json()['id']}/approve").status_code == 404
        assert client.post(f"/admin/change-requests/{r_mfa_404.json()['id']}/approve").status_code == 404

        # Held transfer reject + error branches
        post_transaction(
            session=session,
            idempotency_key=str(uuid.uuid4()),
            idempotency_scope="p19:hseed",
            request_hash=uuid.uuid4().hex,
            entries=[EntryInput(world["funding"].id, -5_000), EntryInput(world["alice"].id, 5_000)],
            description="seed",
        )
        app.dependency_overrides[get_current_user] = lambda: admin1
        assert client.post("/transfers/held", json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["alice"].id), "amount_cents": 100, "description": "same"}).status_code == 400
        assert client.post("/transfers/held", json={"source_account_id": str(world["alice"].id), "destination_account_id": str(uuid.uuid4()), "amount_cents": 100, "description": "missing"}).status_code == 404
        assert client.post("/transfers/held", json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 99_999, "description": "over"}).status_code == 409
        r_h = client.post("/transfers/held", json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 2_000, "description": "to reject"})
        assert r_h.status_code == 202
        hid = r_h.json()["held_transfer_id"]
        assert client.post(f"/transfers/held/{hid}/reject").status_code == 200
        assert client.post(f"/transfers/held/{hid}/reject").status_code == 409
        assert client.post(f"/transfers/held/{uuid.uuid4()}/approve").status_code == 404
        assert client.post(f"/transfers/held/{uuid.uuid4()}/reject").status_code == 404

        # create_balance_hold error checks
        with pytest.raises(InvalidTransaction):
            create_balance_hold(session, account_id=world["alice"].id, amount_cents=0, currency="USD", source_type="TEST")
        assert verify_audit_log_chain(session) == []
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p19_maker_checker_and_held_transfer_branch_coverage(client, session, world):
    from datetime import datetime, timedelta, timezone
    from app.db.models import Account, ChangeRequest
    from app.services.audit import record_audit_event, verify_audit_log_chain
    from app.services.ledger import InvalidTransaction, create_balance_hold

    admin1 = User(id=uuid.uuid4(), email=f"b1-{uuid.uuid4().hex[:6]}@example.com", full_name="B1", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    admin2 = User(id=uuid.uuid4(), email=f"b2-{uuid.uuid4().hex[:6]}@example.com", full_name="B2", password_hash=hash_password("StrongPassword#2026!"), role="ADMIN", status="ACTIVE")
    cust = session.get(User, world["alice"].user_id)
    session.add_all([admin1, admin2])
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    try:
        # Customer forbidden on change-requests
        app.dependency_overrides[get_current_user] = lambda: cust
        assert client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {}}).status_code == 403
        assert client.get("/admin/change-requests").status_code == 403
        assert client.post(f"/admin/change-requests/{uuid.uuid4()}/approve").status_code == 403
        assert client.post(f"/admin/change-requests/{uuid.uuid4()}/reject").status_code == 403

        # Unsupported type & 404s
        app.dependency_overrides[get_current_user] = lambda: admin1
        assert client.post("/admin/change-requests", json={"type": "UNKNOWN", "payload": {}}).status_code == 422
        assert client.post(f"/admin/change-requests/{uuid.uuid4()}/approve").status_code == 404
        assert client.post(f"/admin/change-requests/{uuid.uuid4()}/reject").status_code == 404

        # ROLE_CHANGE invalid role, missing user, and valid approval
        r_bad_role = client.post("/admin/change-requests", json={"type": "ROLE_CHANGE", "payload": {"user_id": str(cust.id), "role": "SUPER"}})
        r_missing_u = client.post("/admin/change-requests", json={"type": "ROLE_CHANGE", "payload": {"user_id": str(uuid.uuid4()), "role": "AUDITOR"}})
        r_ok_role = client.post("/admin/change-requests", json={"type": "ROLE_CHANGE", "payload": {"user_id": str(cust.id), "role": "AUDITOR"}})
        r_rej = client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {"user_id": str(cust.id)}})

        # List with filter
        listed = client.get("/admin/change-requests?status_filter=PENDING")
        assert listed.status_code == 200 and len(listed.json()) >= 4

        # Self-reject blocked
        assert client.post(f"/admin/change-requests/{r_rej.json()['id']}/reject").status_code == 409

        # Checker processes them
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{r_bad_role.json()['id']}/approve").status_code == 422
        assert client.post(f"/admin/change-requests/{r_missing_u.json()['id']}/approve").status_code == 404
        assert client.post(f"/admin/change-requests/{r_ok_role.json()['id']}/approve").status_code == 200
        assert client.post(f"/admin/change-requests/{r_ok_role.json()['id']}/approve").status_code == 409
        assert client.post(f"/admin/change-requests/{r_rej.json()['id']}/reject").status_code == 200
        assert client.post(f"/admin/change-requests/{r_rej.json()['id']}/reject").status_code == 409

        # Expired change request
        exp_cr = ChangeRequest(type="MFA_RESET", payload={"user_id": str(cust.id)}, requested_by=admin1.id, status="PENDING", expires_at=datetime.now(timezone.utc) - timedelta(hours=1))
        session.add(exp_cr)
        session.commit()
        assert client.post(f"/admin/change-requests/{exp_cr.id}/approve").status_code == 409

        # ACCOUNT_STATUS invalid status, missing account, system account
        app.dependency_overrides[get_current_user] = lambda: admin1
        r_as1 = client.post("/admin/change-requests", json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(world["alice"].id), "status": "BOGUS"}})
        r_as2 = client.post("/admin/change-requests", json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(uuid.uuid4()), "status": "FROZEN"}})
        r_as3 = client.post("/admin/change-requests", json={"type": "ACCOUNT_STATUS", "payload": {"account_id": str(world["funding"].id), "status": "FROZEN"}})
        r_dep_bad = client.post("/admin/change-requests", json={"type": "MANUAL_DEPOSIT", "payload": {"account_id": str(world["alice"].id), "amount_cents": -5}})
        r_dep_404 = client.post("/admin/change-requests", json={"type": "MANUAL_DEPOSIT", "payload": {"account_id": str(uuid.uuid4()), "amount_cents": 100}})
        r_mfa_404 = client.post("/admin/change-requests", json={"type": "MFA_RESET", "payload": {"user_id": str(uuid.uuid4())}})
        app.dependency_overrides[get_current_user] = lambda: admin2
        assert client.post(f"/admin/change-requests/{r_as1.json()['id']}/approve").status_code == 422
        assert client.post(f"/admin/change-requests/{r_as2.json()['id']}/approve").status_code == 404
        assert client.post(f"/admin/change-requests/{r_as3.json()['id']}/approve").status_code == 400
        assert client.post(f"/admin/change-requests/{r_dep_bad.json()['id']}/approve").status_code == 422
        assert client.post(f"/admin/change-requests/{r_dep_404.json()['id']}/approve").status_code == 404
        assert client.post(f"/admin/change-requests/{r_mfa_404.json()['id']}/approve").status_code == 404

        # Held transfer reject + error branches
        post_transaction(
            session=session,
            idempotency_key=str(uuid.uuid4()),
            idempotency_scope="p19:hseed",
            request_hash=uuid.uuid4().hex,
            entries=[EntryInput(world["funding"].id, -5_000), EntryInput(world["alice"].id, 5_000)],
            description="seed",
        )
        app.dependency_overrides[get_current_user] = lambda: admin1
        assert client.post("/transfers/held", json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["alice"].id), "amount_cents": 100, "description": "same"}).status_code == 400
        assert client.post("/transfers/held", json={"source_account_id": str(world["alice"].id), "destination_account_id": str(uuid.uuid4()), "amount_cents": 100, "description": "missing"}).status_code == 404
        assert client.post("/transfers/held", json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 99_999, "description": "over"}).status_code == 409
        r_h = client.post("/transfers/held", json={"source_account_id": str(world["alice"].id), "destination_account_id": str(world["bob"].id), "amount_cents": 2_000, "description": "to reject"})
        assert r_h.status_code == 202
        hid = r_h.json()["held_transfer_id"]
        assert client.post(f"/transfers/held/{hid}/reject").status_code == 200
        assert client.post(f"/transfers/held/{hid}/reject").status_code == 409
        assert client.post(f"/transfers/held/{uuid.uuid4()}/approve").status_code == 404
        assert client.post(f"/transfers/held/{uuid.uuid4()}/reject").status_code == 404

        # create_balance_hold error checks
        with pytest.raises(InvalidTransaction):
            create_balance_hold(session, account_id=world["alice"].id, amount_cents=0, currency="USD", source_type="TEST")
        assert verify_audit_log_chain(session) == []
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p19_change_password_email_backend_and_hold_edge_cases(client, session, world, monkeypatch):
    from app.services.email import SMTPEmailSender, get_email_sender
    from app.services.ledger import AccountNotFound, InvalidTransaction, create_balance_hold
    from app.security.tokens import create_access_token

    # 1. /auth/change-password full lifecycle (weak, same, wrong current, success)
    pwd = "StrongPassword#2026!"
    u = User(id=uuid.uuid4(), email=f"cp-{uuid.uuid4().hex[:6]}@example.com", full_name="CP", password_hash=hash_password(pwd), role="CUSTOMER", status="ACTIVE")
    session.add(u)
    session.commit()

    prev = app.dependency_overrides.pop(get_current_user, None)
    try:
        hdrs = {"Authorization": f"Bearer {create_access_token(u.id)}"}
        assert client.post("/auth/change-password", headers=hdrs, json={"current_password": pwd, "new_password": "weak"}).status_code == 422
        assert client.post("/auth/change-password", headers=hdrs, json={"current_password": pwd, "new_password": pwd}).status_code == 400
        assert client.post("/auth/change-password", headers=hdrs, json={"current_password": "WrongPassword#2026!", "new_password": "NewStrongPassword#2026!"}).status_code == 400
        assert client.post("/auth/change-password", headers=hdrs, json={"current_password": pwd, "new_password": "NewStrongPassword#2026!"}).status_code == 200
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev

    # 2. get_email_sender smtp & mailpit branches
    monkeypatch.setenv("FINGUARD_EMAIL_BACKEND", "smtp")
    monkeypatch.setenv("FINGUARD_SMTP_HOST", "smtp.example.com")
    assert isinstance(get_email_sender(), SMTPEmailSender)
    monkeypatch.setenv("FINGUARD_EMAIL_BACKEND", "mailpit")
    assert isinstance(get_email_sender(), SMTPEmailSender)

    # 3. create_balance_hold missing & non-active account
    with pytest.raises(AccountNotFound):
        create_balance_hold(session, account_id=uuid.uuid4(), amount_cents=100, currency="USD", source_type="TEST")
    world["bob"].status = "FROZEN"
    session.commit()
    with pytest.raises(InvalidTransaction):
        create_balance_hold(session, account_id=world["bob"].id, amount_cents=100, currency="USD", source_type="TEST")
