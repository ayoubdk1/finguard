"""Focused unit tests for security/service helpers with low branch coverage."""

from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.security import dependencies as deps
from app.security import mfa
from app.security.passwords import validate_password_policy
from app.services.outbox import enqueue_transfer_posted
from app.workers import outbox_publisher


def _req(path="/accounts"):
    return SimpleNamespace(url=SimpleNamespace(path=path))


# ---------------- dependencies ----------------

def test_demo_mode_rules(monkeypatch):
    monkeypatch.setenv("FINGUARD_ENV", "production")
    monkeypatch.setenv("FINGUARD_DEMO_MODE", "1")
    with pytest.raises(RuntimeError):
        deps.is_demo_mode_allowed()
    monkeypatch.setenv("FINGUARD_ENV", "development")
    monkeypatch.delenv("FINGUARD_STRICT_AUTH", raising=False)
    assert deps.is_demo_mode_allowed() is True
    monkeypatch.setenv("FINGUARD_STRICT_AUTH", "1")
    assert deps.is_demo_mode_allowed() is False


def test_get_current_user_demo_and_missing(monkeypatch):
    monkeypatch.setenv("FINGUARD_ENV", "development")
    monkeypatch.setenv("FINGUARD_DEMO_MODE", "1")
    monkeypatch.delenv("FINGUARD_STRICT_AUTH", raising=False)
    user = deps.get_current_user(_req(), None)
    assert user.role == "ADMIN"
    with pytest.raises(HTTPException) as exc:
        deps.get_current_user(_req("/auth/me"), None)
    assert exc.value.status_code == 401


def test_get_current_user_unknown_user(monkeypatch):
    monkeypatch.setattr(deps, "verify_access_token_claims", lambda t: {"jti": "j", "sub": str(uuid4())})
    monkeypatch.setattr(deps, "is_access_token_revoked", lambda j: False)

    class FakeSession:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, *a):
            return None

    monkeypatch.setattr(deps, "SessionLocal", FakeSession)
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="x")
    with pytest.raises(HTTPException) as exc:
        deps.get_current_user(_req(), creds)
    assert exc.value.status_code == 401


def test_optional_current_user(monkeypatch):
    assert deps.get_optional_current_user(_req(), None) is None
    sentinel = object()
    monkeypatch.setattr(deps, "get_current_user", lambda r, c: sentinel)
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="x")
    assert deps.get_optional_current_user(_req(), creds) is sentinel


def test_require_role_and_permission():
    admin = SimpleNamespace(role="ADMIN")
    customer = SimpleNamespace(role="CUSTOMER")
    checker = deps.require_role("ADMIN")
    assert checker(admin) is admin
    with pytest.raises(HTTPException):
        checker(customer)

    perm = deps.Permission.ACCOUNT_READ_ALL
    pchecker = deps.require_permission(perm)
    assert pchecker(admin) is admin
    with pytest.raises(HTTPException):
        pchecker(customer)


def test_ensure_user_owns_account_id_shortcuts():
    assert deps.ensure_user_owns_account_id(None, SimpleNamespace(role="CUSTOMER")) is None
    assert deps.ensure_user_owns_account_id(uuid4(), SimpleNamespace(role="ADMIN"), require_write=True) is None


def test_require_recent_login(monkeypatch):
    assert deps.require_recent_login(None) is None

    def bad(token):
        raise ValueError("bad token")

    monkeypatch.setattr(deps, "verify_access_token_claims", bad)
    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="x")
    with pytest.raises(HTTPException) as exc:
        deps.require_recent_login(creds)
    assert exc.value.status_code == 401

    monkeypatch.setattr(deps, "verify_access_token_claims", lambda t: {"auth_time": 0})
    with pytest.raises(HTTPException) as exc:
        deps.require_recent_login(creds)
    assert exc.value.status_code == 403


# ---------------- passwords ----------------

@pytest.mark.parametrize("pw", ["ABCDEFGHIJK1!", "abcdefghijk1!", "Abcdefghijkl!", "Abcdefghijk12"])
def test_password_policy_branches(pw):
    with pytest.raises(ValueError):
        validate_password_policy(pw)


# ---------------- mfa ----------------

def test_mfa_key_handling(monkeypatch):
    monkeypatch.setenv("FINGUARD_ENV", "production")
    monkeypatch.delenv("FINGUARD_MFA_ENCRYPTION_KEY", raising=False)
    with pytest.raises(RuntimeError):
        mfa._get_fernet_keys()

    monkeypatch.setenv("FINGUARD_ENV", "development")
    monkeypatch.setenv("FINGUARD_MFA_ENCRYPTION_KEY", "new-key")
    monkeypatch.setenv("FINGUARD_MFA_PREVIOUS_KEYS", "old:old-key, ,other-key")
    enc = mfa.encrypt_mfa_secret("SECRET")
    assert mfa.encrypt_mfa_secret(enc) == enc
    assert mfa.decrypt_mfa_secret(enc) == "SECRET"
    with pytest.raises(ValueError):
        mfa.decrypt_mfa_secret("enc:v2:k1")
    with pytest.raises(ValueError):
        mfa.decrypt_mfa_secret("enc:v2:k1:garbage")
    with pytest.raises(ValueError):
        mfa.decrypt_mfa_secret("enc:v1:abc")
    assert mfa.decrypt_mfa_secret("plain") == "plain"


def test_totp_helpers():
    secret = mfa.generate_mfa_secret()
    assert "otpauth://" in mfa.generate_totp_uri(secret, "a@b.c")
    assert mfa.verify_totp_code(secret, "abc") is False
    import pyotp

    now = 1_700_000_000
    code = pyotp.TOTP(secret).at(now)
    step = mfa.verify_totp_with_step(secret, code, now=now)
    assert step is not None
    assert mfa.verify_totp_with_step(secret, code, last_step=step, now=now) is None
    with pytest.raises(NotImplementedError):
        mfa.KeyProvider().get_active_key()


# ---------------- outbox ----------------

def test_enqueue_transfer_posted_validation():
    class S:
        def add(self, obj):
            self.obj = obj

    kw = dict(transaction_id=uuid4(), source_account_id=uuid4(), destination_account_id=uuid4())
    with pytest.raises(ValueError):
        enqueue_transfer_posted(S(), amount_cents=0, currency="TND", **kw)
    with pytest.raises(ValueError):
        enqueue_transfer_posted(S(), amount_cents=10, currency="T1", **kw)
    ev = enqueue_transfer_posted(S(), amount_cents=10, currency="usd", **kw)
    assert ev.payload["currency"] == "USD"


# ---------------- outbox worker ----------------

def test_outbox_worker_loop(monkeypatch):
    calls = {"n": 0}

    def fake_publish(*a, **k):
        calls["n"] += 1
        if calls["n"] == 1:
            return 2
        raise RuntimeError("boom")

    def fake_sleep(_):
        if calls["n"] >= 2:
            outbox_publisher._running = False

    monkeypatch.setattr(outbox_publisher, "new_producer", lambda: object())
    monkeypatch.setattr(outbox_publisher, "publish_batch", fake_publish)
    monkeypatch.setattr(outbox_publisher.time, "sleep", fake_sleep)
    monkeypatch.setattr(outbox_publisher.signal, "signal", lambda *a: None)
    monkeypatch.setattr(outbox_publisher, "_running", True)
    outbox_publisher.run_worker(0)
    assert calls["n"] == 2
    outbox_publisher._running = True
    outbox_publisher._handle_stop(None, None)
    assert outbox_publisher._running is False
    outbox_publisher._running = True
