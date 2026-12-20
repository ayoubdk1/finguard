import json
import re
from pathlib import Path
from fastapi.routing import APIRoute

from app.db.models import FraudAlertStatus
from app.main import app


PUBLIC_PATHS = {
    "/health",
    "/fx/rates",
    "/health/ready",
    "/metrics",
    "/auth/register",
    "/auth/login",
    "/auth/mfa/login",
    "/auth/refresh",
    "/auth/logout",
    "/auth/forgot-password",
    "/auth/reset-password",
    "/openapi.json",
    "/docs",
    "/docs/oauth2-redirect",
    "/redoc",
}


def test_p1_openapi_spec_valid_and_no_secret_leaks():
    spec = app.openapi()
    assert spec.get("openapi", "").startswith("3.")
    assert len(spec.get("paths", {})) >= 50

    serialized = json.dumps(spec)
    for forbidden in ("password_hash", "mfa_secret", "totp_secret"):
        assert forbidden not in serialized, f"Sensitive field {forbidden} leaked in OpenAPI"

    for route in app.routes:
        normalized_path = route.path.removeprefix("/v1") or "/"
        if not isinstance(route, APIRoute) or normalized_path in PUBLIC_PATHS:
            continue
        deps = [d.call.__name__ for d in route.dependant.dependencies if hasattr(d.call, "__name__")]
        assert "get_current_user" in deps, f"Route {route.path} missing get_current_user"


def test_p1_frontend_api_paths_exist_in_openapi():
    root = Path(__file__).resolve().parents[2]
    api_ts = (root / "frontend" / "src" / "services" / "api.ts").read_text(encoding="utf-8")
    spec_paths = set(app.openapi().get("paths", {}).keys())

    matches = re.findall(r"""\$\{API_BASE_URL\}(/[^`'"?\n]+)""", api_ts)
    assert len(matches) >= 15

    for raw in matches:
        clean = raw.split("?")[0]
        parts = re.split(r"\$\{[^}]+\}", clean)
        pattern = "^" + r"\{[^}]+\}".join(re.escape(p) for p in parts) + "$"
        assert any(re.match(pattern, p) for p in spec_paths), (
            f"Frontend API path {clean} not found in backend OpenAPI paths"
        )


def test_p1_shared_domain_enums_aligned():
    spec = app.openapi()
    schemas = spec.get("components", {}).get("schemas", {})
    spec_text = json.dumps(schemas)
    for currency in ("TND", "USD", "EUR"):
        assert currency in spec_text
    for acct_status in ("ACTIVE", "FROZEN", "DORMANT", "CLOSED"):
        assert acct_status in spec_text
    assert {s.value for s in FraudAlertStatus} == {"PENDING", "INVESTIGATING", "APPROVED", "BLOCKED"}
    for decision in ("APPROVED", "BLOCKED"):
        assert decision in spec_text
