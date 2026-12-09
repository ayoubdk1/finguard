import uuid
from decimal import Decimal

from app.db.models import Account, AccountType, ExchangeRate, User
from app.main import app
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password
from app.services.ledger import EntryInput, get_balance, post_transaction


def _persisted_admin(session) -> User:
    u = User(
        id=uuid.uuid4(),
        email=f"tr-adm-{uuid.uuid4().hex[:6]}@example.com",
        full_name="Treasury Admin",
        password_hash=hash_password("StrongPassword#2026!"),
        role="ADMIN",
        status="ACTIVE",
    )
    session.add(u)
    session.commit()
    return u


def test_p21_fx_quotes_and_exposure_monitoring(client, session, world):
    admin = _persisted_admin(session)
    session.add(ExchangeRate(base_currency="USD", target_currency="EUR", rate=Decimal("920000"), fee_bps=50))
    from sqlalchemy import select
    fx_acct = session.scalar(select(Account).where(Account.account_type == AccountType.SYSTEM, Account.name == "SYSTEM_FX", Account.currency == "USD"))
    if fx_acct is None:
        fx_acct = Account(name="SYSTEM_FX", account_type=AccountType.SYSTEM, currency="USD")
        session.add(fx_acct)
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        r_q = client.post("/fx/quotes", json={"base_currency": "USD", "target_currency": "EUR", "source_amount_cents": 10_000})
        assert r_q.status_code == 201
        q = r_q.json()
        assert q["converted_amount_cents"] > 0 and q["fee_cents"] == 50

        assert client.post("/fx/quotes", json={"base_currency": "USD", "target_currency": "USD", "source_amount_cents": 100}).status_code == 400

        r_exp = client.get("/fx/exposure")
        assert r_exp.status_code == 200
        assert "positions_cents" in r_exp.json()
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p21_disputes_provisional_credit_win_and_loss_clawback(client, session, world):
    admin = _persisted_admin(session)
    src = world["alice"]
    dst = world["bob"]
    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p21:seed",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -20_000), EntryInput(src.id, 20_000)],
        description="seed",
    )
    tx1 = post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p21:tx1",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(src.id, -4_000), EntryInput(dst.id, 4_000)],
        description="disputed 1",
    )
    tx2 = post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p21:tx2",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(src.id, -3_000), EntryInput(dst.id, 3_000)],
        description="disputed 2",
    )

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        assert client.post("/disputes", json={"transaction_id": str(tx1.id), "reason": "INVALID"}).status_code == 422

        d1 = client.post("/disputes", json={"transaction_id": str(tx1.id), "reason": "CHARGEBACK"})
        assert d1.status_code == 201
        assert get_balance(session, src.id) == 17_000
        r_loss = client.post(f"/disputes/{d1.json()['dispute_id']}/resolve", json={"outcome": "RESOLVED_LOSS"})
        assert r_loss.status_code == 200
        assert get_balance(session, src.id) == 13_000
        assert client.post(f"/disputes/{d1.json()['dispute_id']}/resolve", json={"outcome": "RESOLVED_WIN"}).status_code == 409

        d2 = client.post("/disputes", json={"transaction_id": str(tx2.id), "reason": "FRAUD"})
        assert d2.status_code == 201
        assert client.post(f"/disputes/{d2.json()['dispute_id']}/resolve", json={"outcome": "RESOLVED_WIN"}).status_code == 200
        assert get_balance(session, src.id) == 16_000
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p21_bank_statement_import_and_reconciliation_breaks(client, session, world):
    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p21:recon",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -8_888), EntryInput(world["alice"].id, 8_888)],
        description="wire in",
    )
    ref1 = f"REF-{uuid.uuid4().hex[:8]}"
    ref2 = f"REF-{uuid.uuid4().hex[:8]}"
    csv_body = "\n".join([
        "external_ref,value_date,amount_cents,currency,counterparty",
        f"{ref1},2026-11-29,8888,USD,BankA",
        f"{ref2},2026-11-29,777777,USD,BankB",
    ])

    r = client.post("/reconciliation/statements/import", json={"csv_content": csv_body})
    assert r.status_code == 200
    data = r.json()
    assert data["imported"] == 2
    assert data["matched"] >= 1
    assert data["breaks_created"] >= 1

    cust = session.get(User, world["alice"].user_id)
    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: cust
    try:
        assert client.get("/fx/exposure").status_code == 403
        assert client.post("/disputes", json={"transaction_id": str(uuid.uuid4()), "reason": "FRAUD"}).status_code == 403
        assert client.post("/reconciliation/statements/import", json={"csv_content": csv_body}).status_code == 403
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev
