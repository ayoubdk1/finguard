"""P2 Disposable Testcontainers Integration Suite."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _require_docker() -> None:
    try:
        import docker  # type: ignore
        docker.from_env().ping()
    except Exception as exc:
        pytest.skip(f"Docker daemon unavailable for Testcontainers: {exc}")


@pytest.mark.testcontainers
@pytest.mark.integration
def test_testcontainers_postgres_alembic_and_rollback():
    _require_docker()
    from testcontainers.postgres import PostgresContainer

    with PostgresContainer("postgres:16-alpine", driver="psycopg") as pg:
        url = pg.get_connection_url()
        env = os.environ.copy()
        env["DATABASE_URL"] = url
        res = subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"Alembic failed: {res.stderr}"

        eng = create_engine(url)
        try:
            tables = set(inspect(eng).get_table_names())
            for expected in ("users", "accounts", "transactions", "ledger_entries", "outbox_events"):
                assert expected in tables, f"Missing migrated table: {expected}"

            with pytest.raises(RuntimeError):
                with eng.begin() as conn:
                    conn.execute(
                        text(
                            "INSERT INTO accounts (id, name, account_type, currency, status) "
                            "VALUES (:id, 'RolledBack', 'CUSTOMER', 'TND', 'ACTIVE')"
                        ),
                        {"id": uuid.uuid4()},
                    )
                    raise RuntimeError("force rollback")

            with eng.connect() as conn:
                cnt = conn.execute(text("SELECT count(*) FROM accounts WHERE name = 'RolledBack'")).scalar()
                assert cnt == 0
        finally:
            eng.dispose()


@pytest.mark.testcontainers
@pytest.mark.integration
def test_testcontainers_redis_token_revocation_and_rate_limit(monkeypatch):
    _require_docker()
    from testcontainers.redis import RedisContainer

    from app.security import rate_limit, tokens

    with RedisContainer("redis:7-alpine") as rc:
        host = rc.get_container_host_ip()
        port = rc.get_exposed_port(6379)
        monkeypatch.setenv("FINGUARD_REDIS_URL", f"redis://{host}:{port}/0")

        if hasattr(tokens, "_redis_client"):
            monkeypatch.setattr(tokens, "_redis_client", None, raising=False)
        if hasattr(rate_limit, "_redis_client"):
            monkeypatch.setattr(rate_limit, "_redis_client", None, raising=False)

        jti = f"tc-jti-{uuid.uuid4()}"
        assert tokens.is_access_token_revoked(jti) is False
        tokens.revoke_access_token(jti, exp=time.time() + 60)
        assert tokens.is_access_token_revoked(jti) is True

        client = rate_limit._get_redis_client()
        assert client is not None
        assert client.ping() is True


@pytest.mark.testcontainers
@pytest.mark.integration
def test_testcontainers_redpanda_event_roundtrip():
    _require_docker()
    kafka_pkg = pytest.importorskip("confluent_kafka")
    from testcontainers.kafka import RedpandaContainer

    with RedpandaContainer("redpandadata/redpanda:v24.2.10") as rp:
        bootstrap = rp.get_bootstrap_server()
        topic = f"finguard.tc.{uuid.uuid4().hex[:8]}"

        producer = kafka_pkg.Producer({"bootstrap.servers": bootstrap})
        payload = {"event_type": "transfer.completed", "transaction_id": str(uuid.uuid4()), "amount_cents": 50_000}
        producer.produce(topic, value=json.dumps(payload).encode("utf-8"))
        producer.flush(timeout=10)

        consumer = kafka_pkg.Consumer(
            {"bootstrap.servers": bootstrap, "group.id": f"tc-group-{uuid.uuid4().hex[:6]}", "auto.offset.reset": "earliest"}
        )
        consumer.subscribe([topic])
        try:
            msg = None
            for _ in range(20):
                polled = consumer.poll(timeout=1.0)
                if polled is not None and not polled.error():
                    msg = polled
                    break
            assert msg is not None, "Did not receive event from Redpanda testcontainer"
            decoded = json.loads(msg.value().decode("utf-8"))
            assert decoded["transaction_id"] == payload["transaction_id"]
            assert decoded["amount_cents"] == 50_000
        finally:
            consumer.close()
