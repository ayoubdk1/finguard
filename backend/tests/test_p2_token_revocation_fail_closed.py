import time
import pytest
from fastapi import HTTPException

from app.security import rate_limit, tokens


class _BrokenRedis:
    def setex(self, *args, **kwargs):
        raise ConnectionError("redis down")

    def get(self, *args, **kwargs):
        raise ConnectionError("redis down")


def test_token_revocation_fails_closed_when_redis_configured_or_prod(monkeypatch):
    monkeypatch.setattr(rate_limit, "_get_redis_client", lambda: _BrokenRedis())
    monkeypatch.setenv("FINGUARD_REDIS_URL", "redis://localhost:6379/0")

    with pytest.raises(HTTPException) as exc_rev:
        tokens.revoke_access_token("jti-fail-1", time.time() + 60)
    assert exc_rev.value.status_code == 503

    with pytest.raises(HTTPException) as exc_chk:
        tokens.is_access_token_revoked("jti-fail-2")
    assert exc_chk.value.status_code == 503
