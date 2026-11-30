from __future__ import annotations

import uuid

from app.core.problem_details import _status_title


def test_p26_problem_details_404_and_422(client) -> None:
    missing_id = uuid.uuid4()
    resp_404 = client.get(f"/v1/accounts/{missing_id}/balance")
    assert resp_404.status_code == 404
    assert resp_404.headers["content-type"].startswith("application/problem+json")
    assert resp_404.headers.get("x-api-version") == "v1"
    body_404 = resp_404.json()
    assert body_404["status"] == 404
    assert body_404["title"] == "Not Found"
    assert body_404["type"].endswith("/http-404")
    assert body_404["instance"] == f"/v1/accounts/{missing_id}/balance"
    assert "detail" in body_404

    resp_422 = client.post("/v1/auth/login", json={})
    assert resp_422.status_code == 422
    assert resp_422.headers["content-type"].startswith("application/problem+json")
    assert resp_422.headers.get("x-api-version") == "v1"
    body_422 = resp_422.json()
    assert body_422["status"] == 422
    assert body_422["type"].endswith("/validation-error")
    assert isinstance(body_422["detail"], list)
    assert body_422["instance"] == "/v1/auth/login"


def test_p26_v1_routes_and_openapi(client) -> None:
    resp = client.get("/v1/accounts")
    assert resp.status_code == 200
    assert resp.headers.get("x-api-version") == "v1"

    schema = client.get("/openapi.json").json()
    paths = schema.get("paths", {})
    assert "/v1/accounts" in paths
    assert "/v1/transfers" in paths
    assert "/accounts" in paths


def test_p26_status_title_fallback() -> None:
    assert _status_title(404) == "Not Found"
    assert _status_title(599) == "HTTP Error"
