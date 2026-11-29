import uuid

from app.db.models import Customer, User
from app.main import app
from app.security.dependencies import get_current_user
from app.security.passwords import hash_password
from app.services.compliance import decrypt_customer_national_id
from app.services.ledger import EntryInput, post_transaction


def _officer(session) -> User:
    u = User(
        id=uuid.uuid4(),
        email=f"co-{uuid.uuid4().hex[:6]}@example.com",
        full_name="Compliance Officer",
        password_hash=hash_password("StrongPassword#2026!"),
        role="COMPLIANCE_OFFICER",
        status="ACTIVE",
    )
    session.add(u)
    session.commit()
    return u


def test_p22_kyc_onboarding_encryption_verification_and_erasure(client, session, world):
    officer = _officer(session)
    cust_user = session.get(User, world["alice"].user_id)

    prev = app.dependency_overrides.get(get_current_user)
    try:
        # Customer forbidden on compliance endpoints (no tipping-off)
        app.dependency_overrides[get_current_user] = lambda: cust_user
        assert client.get("/compliance/aml/cases").status_code == 403
        assert client.post("/compliance/screen", json={"name": "Alice"}).status_code == 403

        app.dependency_overrides[get_current_user] = lambda: officer
        r_onb = client.post(
            "/compliance/customers",
            json={
                "user_id": str(cust_user.id),
                "legal_name": "Alice Ben Ali",
                "dob": "1995-05-12",
                "nationality": "TUN",
                "national_id": "09876543",
                "address": "Sfax, Tunisia",
            },
        )
        assert r_onb.status_code == 201
        cid = r_onb.json()["customer_id"]
        assert r_onb.json()["risk_rating"] == "LOW"

        # National ID is encrypted at rest
        db_cust = session.get(Customer, uuid.UUID(cid))
        assert db_cust is not None and db_cust.national_id_encrypted != "09876543"
        assert decrypt_customer_national_id(db_cust) == "09876543"

        # Duplicate onboarding returns 409
        assert client.post(
            "/compliance/customers",
            json={"user_id": str(cust_user.id), "legal_name": "Alice", "dob": "1995-05-12", "nationality": "TUN", "national_id": "09876543"},
        ).status_code == 409

        # Verify KYC + document SHA-256
        r_ver = client.post(
            f"/compliance/customers/{cid}/verify",
            json={"kyc_tier": "TIER_2", "doc_type": "NATIONAL_ID", "storage_ref": "s3://kyc/doc1.pdf", "sha256": "a" * 64},
        )
        assert r_ver.status_code == 200
        assert r_ver.json()["kyc_status"] == "VERIFIED" and r_ver.json()["kyc_tier"] == "TIER_2"

        # Legal hold blocks erasure, clearing it allows PII scrubbing
        db_cust.legal_hold = True
        session.commit()
        assert client.post(f"/compliance/customers/{cid}/erase").status_code == 409
        db_cust.legal_hold = False
        session.commit()
        assert client.post(f"/compliance/customers/{cid}/erase").status_code == 200
        session.refresh(db_cust)
        assert db_cust.legal_name.startswith("REDACTED-")
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev


def test_p22_sanctions_fuzzy_screening_and_aml_structuring_detector(client, session, world):
    officer = _officer(session)
    src = world["alice"]
    dst = world["bob"]

    post_transaction(
        session=session,
        idempotency_key=str(uuid.uuid4()),
        idempotency_scope="p22:seed",
        request_hash=uuid.uuid4().hex,
        entries=[EntryInput(world["funding"].id, -5_000_000), EntryInput(src.id, 5_000_000)],
        description="seed",
    )
    # 3 near-threshold transfers (900,000 cents = 90% of 1,000,000 reporting threshold)
    for i in range(3):
        post_transaction(
            session=session,
            idempotency_key=str(uuid.uuid4()),
            idempotency_scope=f"p22:struct:{i}",
            request_hash=uuid.uuid4().hex,
            entries=[EntryInput(src.id, -900_000), EntryInput(dst.id, 900_000)],
            description=f"split {i}",
        )

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: officer
    try:
        hit = client.post("/compliance/screen", json={"name": "Viktor Volkov"}).json()
        assert hit["hit"] is True and hit["matched_name"] == "VICTOR VOLKOV"
        clean = client.post("/compliance/screen", json={"name": "Ayoub Ben Salem"}).json()
        assert clean["hit"] is False

        scan = client.post("/compliance/aml/scan")
        assert scan.status_code == 200 and scan.json()["cases_created"] >= 1
        cases = client.get("/compliance/aml/cases")
        assert cases.status_code == 200 and len(cases.json()) >= 1
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev
