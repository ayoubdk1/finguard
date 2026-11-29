import uuid
from datetime import date, datetime, timezone

from app.db.models import BusinessCalendar, User
from app.main import app
from app.security.dependencies import get_current_user
from app.services.banking_ops import (
    calculate_scheduled_fee,
    compute_value_date,
    generate_tunisian_iban,
    validate_iban,
)
from app.services.ledger import EntryInput, post_transaction


def test_p24_iban_mod97_and_beneficiary_registration(client, session, world):
    iban = generate_tunisian_iban()
    assert iban.startswith("TN") and len(iban) == 24
    assert validate_iban(iban) is True
    assert validate_iban("TN0004018000000000000000") is False
    assert validate_iban("BAD") is False

    u = session.get(User, world["alice"].user_id)
    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: u
    try:
        assert client.post("/beneficiaries", json={"account_number": "TN0004018000000000000000", "name": "Bad"}).status_code == 422
        r1 = client.post("/beneficiaries", json={"account_number": iban, "name": "Bob Supplier"})
        assert r1.status_code == 201 and r1.json()["account_number"] == iban
        assert client.post("/beneficiaries", json={"account_number": iban, "name": "Dup"}).status_code == 409
        listed = client.get("/beneficiaries").json()
        assert any(b["account_number"] == iban for b in listed)
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p24_value_date_cutoff_holidays_eod_and_fee_schedules(client, session, world):
    # Before 16:00 UTC on Monday -> same day; after 16:00 UTC -> Tuesday; holiday rolls forward
    mon_morning = datetime(2026, 11, 30, 10, 0, tzinfo=timezone.utc)
    mon_evening = datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc)
    assert compute_value_date(session, mon_morning) == date(2026, 11, 30)
    assert compute_value_date(session, mon_evening) == date(2026, 12, 1)

    session.add(BusinessCalendar(cal_date=date(2026, 12, 1), is_business_day=False, holiday_name="Bank Holiday"))
    session.commit()
    assert compute_value_date(session, mon_evening) == date(2026, 12, 2)

    # Fee schedules: FX_TRANSFER TIER_1 = 100 flat + 50 bps (0.5%)
    assert calculate_scheduled_fee(session, product="FX_TRANSFER", customer_tier="TIER_1", amount_cents=100_000) == 600
    assert calculate_scheduled_fee(session, product="UNKNOWN", customer_tier="TIER_1", amount_cents=100_000) == 0
    r_fee = client.get("/fees/quote?product=FX_TRANSFER&customer_tier=TIER_2&amount_cents=100000")
    assert r_fee.status_code == 200 and r_fee.json()["fee_cents"] == 350

    # EOD snapshot run
    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p24:eod",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -12_000), EntryInput(world["alice"].id, 12_000)],
        description="eod seed",
    )
    r_eod = client.post("/admin/eod/run?business_date=2026-11-29")
    assert r_eod.status_code == 200
    assert r_eod.json()["trial_balance_ok"] is True
    assert r_eod.json()["snapshots_written"] >= 2
