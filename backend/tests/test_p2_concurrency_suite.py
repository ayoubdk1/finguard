"""P2 Concurrency & Race-Condition Test Suite."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Account,
    AccountBalance,
    AccountType,
    LedgerEntry,
    Transaction,
    TransactionStatus,
    User,
)
from app.db.session import engine
from app.main import app
from app.security.passwords import hash_password
from app.security.tokens import create_access_token


def _seed_tnd_accounts(balance_a: int = 100_000, balance_b: int = 0) -> dict:
    run = uuid.uuid4().hex[:10]
    with Session(engine) as s:
        user_a = User(
            email=f"conc-a-{run}@test.local",
            full_name="Concurrency A",
            role="ADMIN",
            password_hash=hash_password("TestPass123!"),
        )
        user_b = User(
            email=f"conc-b-{run}@test.local",
            full_name="Concurrency B",
            role="CUSTOMER",
            password_hash=hash_password("TestPass123!"),
        )
        s.add_all([user_a, user_b])
        s.flush()

        funding = s.scalar(
            select(Account).where(
                Account.account_type == AccountType.SYSTEM,
                Account.name == "SYSTEM_FUNDING",
                Account.currency == "TND",
            )
        )
        if funding is None:
            funding = Account(
                name="SYSTEM_FUNDING",
                account_type=AccountType.SYSTEM,
                currency="TND",
            )
            s.add(funding)
            s.flush()

        acc_a = Account(
            user_id=user_a.id,
            name=f"AccA-{run}",
            account_type=AccountType.CUSTOMER,
            currency="TND",
        )
        acc_b = Account(
            user_id=user_b.id,
            name=f"AccB-{run}",
            account_type=AccountType.CUSTOMER,
            currency="TND",
        )
        s.add_all([acc_a, acc_b])
        s.flush()

        for target_acc, amount in ((acc_a, balance_a), (acc_b, balance_b)):
            if amount <= 0:
                continue
            tx = Transaction(
                idempotency_key=f"seed-{run}-{target_acc.id}",
                status=TransactionStatus.POSTED,
            )
            s.add(tx)
            s.flush()
            s.add_all(
                [
                    LedgerEntry(
                        transaction_id=tx.id,
                        account_id=funding.id,
                        amount=-amount,
                        currency="TND",
                    ),
                    LedgerEntry(
                        transaction_id=tx.id,
                        account_id=target_acc.id,
                        amount=amount,
                        currency="TND",
                    ),
                ]
            )
            bal_row = s.get(AccountBalance, target_acc.id)
            if bal_row is None:
                s.add(AccountBalance(account_id=target_acc.id, balance=amount))
            else:
                bal_row.balance += amount
        s.commit()
        token = create_access_token(user_id=user_a.id)
        return {
            "user_a_id": user_a.id,
            "user_b_id": user_b.id,
            "acc_a_id": acc_a.id,
            "acc_b_id": acc_b.id,
            "token": token,
        }


def _cleanup_seed(ids: dict) -> None:
    acc_ids = [ids["acc_a_id"], ids["acc_b_id"]]
    with Session(engine) as s:
        tx_ids = list(
            s.scalars(
                select(LedgerEntry.transaction_id)
                .where(LedgerEntry.account_id.in_(acc_ids))
                .distinct()
            )
        )
        if tx_ids:
            s.query(LedgerEntry).filter(LedgerEntry.transaction_id.in_(tx_ids)).delete(
                synchronize_session=False
            )
            s.query(Transaction).filter(Transaction.id.in_(tx_ids)).delete(
                synchronize_session=False
            )
        s.query(AccountBalance).filter(AccountBalance.account_id.in_(acc_ids)).delete(
            synchronize_session=False
        )
        s.query(Account).filter(Account.id.in_(acc_ids)).delete(synchronize_session=False)
        s.query(User).filter(User.id.in_([ids["user_a_id"], ids["user_b_id"]])).delete(
            synchronize_session=False
        )
        s.commit()


def _get_balance(account_id) -> int:
    with Session(engine) as s:
        total = s.scalar(
            select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                LedgerEntry.account_id == account_id
            )
        )
        return int(total or 0)


@pytest.mark.concurrency
@pytest.mark.integration
def test_concurrent_transfers_100_tnd_vs_two_80_tnd():
    ids = _seed_tnd_accounts(balance_a=100_000, balance_b=0)
    try:
        barrier = threading.Barrier(2)

        def worker(idx: int):
            with TestClient(app) as client:
                barrier.wait(timeout=10)
                return client.post(
                    "/transfers",
                    json={
                        "source_account_id": str(ids["acc_a_id"]),
                        "destination_account_id": str(ids["acc_b_id"]),
                        "amount_cents": 80_000,
                        "currency": "TND",
                        "description": f"conc-{idx}",
                    },
                    headers={
                        "Authorization": f"Bearer {ids['token']}",
                        "Idempotency-Key": f"conc-80-{uuid.uuid4()}",
                    },
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(worker, [1, 2]))

        statuses = sorted(r.status_code for r in responses)
        assert statuses[0] in (400, 409, 422), f"Expected one rejection, got {statuses}"
        assert statuses[1] == 201, f"Expected one 201, got {statuses}"
        assert _get_balance(ids["acc_a_id"]) == 20_000
        assert _get_balance(ids["acc_b_id"]) == 80_000
    finally:
        _cleanup_seed(ids)


@pytest.mark.concurrency
@pytest.mark.integration
def test_concurrent_idempotency_key_race():
    ids = _seed_tnd_accounts(balance_a=100_000, balance_b=0)
    try:
        shared_key = f"idem-race-{uuid.uuid4()}"
        barrier = threading.Barrier(5)

        def worker(_: int):
            with TestClient(app) as client:
                barrier.wait(timeout=10)
                return client.post(
                    "/transfers",
                    json={
                        "source_account_id": str(ids["acc_a_id"]),
                        "destination_account_id": str(ids["acc_b_id"]),
                        "amount_cents": 25_000,
                        "currency": "TND",
                        "description": "idempotency-race",
                    },
                    headers={
                        "Authorization": f"Bearer {ids['token']}",
                        "Idempotency-Key": shared_key,
                    },
                )

        with ThreadPoolExecutor(max_workers=5) as pool:
            responses = list(pool.map(worker, range(5)))

        assert all(r.status_code < 500 for r in responses), [r.text for r in responses]
        assert any(r.status_code == 201 for r in responses)
        assert _get_balance(ids["acc_a_id"]) == 75_000
        assert _get_balance(ids["acc_b_id"]) == 25_000
    finally:
        _cleanup_seed(ids)


@pytest.mark.concurrency
@pytest.mark.integration
def test_concurrent_refund_race_prevents_double_refund():
    ids = _seed_tnd_accounts(balance_a=100_000, balance_b=0)
    try:
        with TestClient(app) as client:
            tr = client.post(
                "/transfers",
                json={
                    "source_account_id": str(ids["acc_a_id"]),
                    "destination_account_id": str(ids["acc_b_id"]),
                    "amount_cents": 40_000,
                    "currency": "TND",
                    "description": "to-refund",
                },
                headers={
                    "Authorization": f"Bearer {ids['token']}",
                    "Idempotency-Key": f"orig-{uuid.uuid4()}",
                },
            )
            assert tr.status_code == 201, tr.text
            transfer_id = tr.json()["transaction_id"]

        barrier = threading.Barrier(4)

        def refund_worker(_: int):
            with TestClient(app) as client:
                barrier.wait(timeout=10)
                return client.post(
                    f"/transfers/{transfer_id}/refund",
                    headers={
                        "Authorization": f"Bearer {ids['token']}",
                        "Idempotency-Key": f"ref-{uuid.uuid4()}",
                    },
                )

        with ThreadPoolExecutor(max_workers=4) as pool:
            responses = list(pool.map(refund_worker, range(4)))

        successes = [r for r in responses if r.status_code in (200, 201)]
        assert len(successes) == 1, f"Expected 1 refund, got {[r.status_code for r in responses]}"
        assert all(r.status_code < 500 for r in responses)
        assert _get_balance(ids["acc_a_id"]) == 100_000
        assert _get_balance(ids["acc_b_id"]) == 0
    finally:
        _cleanup_seed(ids)


@pytest.mark.concurrency
@pytest.mark.integration
def test_concurrent_bidirectional_transfers_conserve_funds():
    ids = _seed_tnd_accounts(balance_a=100_000, balance_b=100_000)
    try:
        barrier = threading.Barrier(2)

        def run_tx(src, dst, amt, label):
            with TestClient(app) as client:
                barrier.wait(timeout=10)
                return client.post(
                    "/transfers",
                    json={
                        "source_account_id": str(src),
                        "destination_account_id": str(dst),
                        "amount_cents": amt,
                        "currency": "TND",
                        "description": label,
                    },
                    headers={
                        "Authorization": f"Bearer {ids['token']}",
                        "Idempotency-Key": f"{label}-{uuid.uuid4()}",
                    },
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            f1 = pool.submit(run_tx, ids["acc_a_id"], ids["acc_b_id"], 30_000, "ab")
            f2 = pool.submit(run_tx, ids["acc_b_id"], ids["acc_a_id"], 20_000, "ba")
            r1, r2 = f1.result(), f2.result()

        assert r1.status_code < 500 and r2.status_code < 500
        assert _get_balance(ids["acc_a_id"]) + _get_balance(ids["acc_b_id"]) == 200_000
    finally:
        _cleanup_seed(ids)
