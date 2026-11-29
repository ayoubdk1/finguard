import uuid
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from app.db.models import User
from app.main import app
from app.security.dependencies import get_current_user
from app.security.mfa import EnvKeyProvider
from app.security.passwords import hash_password
from app.services.ml_governance import compute_psi


def test_p23_env_key_provider_requires_key_unless_explicit_dev_optin(monkeypatch):
    provider = EnvKeyProvider()
    monkeypatch.delenv("FINGUARD_MFA_ENCRYPTION_KEY", raising=False)
    monkeypatch.delenv("FINGUARD_ALLOW_INSECURE_DEV_KEYS", raising=False)
    with pytest.raises(RuntimeError, match="FINGUARD_MFA_ENCRYPTION_KEY is required"):
        provider.get_active_key()

    monkeypatch.setenv("FINGUARD_ALLOW_INSECURE_DEV_KEYS", "1")
    kid, key = provider.get_active_key()
    assert kid == "dev-insecure" and len(key) >= 32

    monkeypatch.setenv("FINGUARD_MFA_ENCRYPTION_KEY", Fernet.generate_key().decode("ascii"))
    monkeypatch.setenv("FINGUARD_MFA_KEY_ID", "kms-v2")
    kid2, _ = provider.get_active_key()
    assert kid2 == "kms-v2"


def test_p23_ml_model_registry_deploy_rollback_thresholds_and_psi(client, session):
    admin = User(
        id=uuid.uuid4(),
        email=f"ml-adm-{uuid.uuid4().hex[:6]}@example.com",
        full_name="ML Admin",
        password_hash=hash_password("StrongPassword#2026!"),
        role="ADMIN",
        status="ACTIVE",
    )
    session.add(admin)
    session.commit()

    prev = app.dependency_overrides.get(get_current_user)
    app.dependency_overrides[get_current_user] = lambda: admin
    try:
        v1 = f"v1-{uuid.uuid4().hex[:6]}"
        v2 = f"v2-{uuid.uuid4().hex[:6]}"
        assert client.post("/fraud/models", json={"version": v1, "sha256": "a" * 64, "metrics": {"pr_auc": 0.91}}).status_code == 201
        assert client.post("/fraud/models", json={"version": v1, "sha256": "a" * 64, "metrics": {"pr_auc": 0.91}}).status_code == 409
        assert client.post("/fraud/models", json={"version": v2, "sha256": "b" * 64, "metrics": {"pr_auc": 0.94}}).status_code == 201

        assert client.post(f"/fraud/models/{v1}/deploy").status_code == 200
        assert client.post(f"/fraud/models/{v2}/deploy").status_code == 200
        assert client.post("/fraud/models/nonexistent/deploy").status_code == 404

        models = {m["version"]: m["status"] for m in client.get("/fraud/models").json()}
        assert models[v2] == "DEPLOYED"
        assert models[v1] == "ROLLED_BACK"

        th = client.get("/fraud/thresholds")
        assert th.status_code == 200 and th.json()["hold_threshold"] == 90
    finally:
        if prev is not None:
            app.dependency_overrides[get_current_user] = prev

    # PSI drift check
    assert compute_psi([0.5, 0.3, 0.2], [0.5, 0.3, 0.2]) == 0.0
    assert compute_psi([0.5, 0.3, 0.2], [0.1, 0.2, 0.7]) > 0.25
    with pytest.raises(ValueError):
        compute_psi([], [])


def test_p23_restore_drill_script_present():
    script = Path(__file__).resolve().parents[2] / "scripts" / "restore_drill.sh"
    assert script.exists()
    content = script.read_text(encoding="utf-8")
    assert "pg_dump" in content and "pg_restore" in content and "reconcile_ledger.py" in content
