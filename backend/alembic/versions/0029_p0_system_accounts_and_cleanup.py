"""add unique constraint on SYSTEM (name, currency) and post append-only deposit correction entries

Revision ID: 0029_p0_sys_acct_uniq
Revises: 0028_scheduled_and_support
Create Date: 2026-12-09 13:35:00.000000
"""

import uuid

from alembic import op
from sqlalchemy import text

revision = "0029_p0_sys_acct_uniq"
down_revision = "0028_scheduled_and_support"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()

    # 1. Ensure SYSTEM_FUNDING exists for every currency that has any SYSTEM account (plus TND, USD, EUR).
    conn.execute(
        text(
            """
            INSERT INTO accounts (id, user_id, name, account_type, currency, gl_code, created_at)
            SELECT gen_random_uuid(), NULL, 'SYSTEM_FUNDING', 'SYSTEM', c, '1000', NOW()
            FROM (
                SELECT DISTINCT currency AS c FROM accounts WHERE account_type = 'SYSTEM'
                UNION
                SELECT unnest(ARRAY['TND', 'USD', 'EUR']) AS c
            ) cur
            WHERE NOT EXISTS (
                SELECT 1 FROM accounts a
                WHERE a.account_type = 'SYSTEM' AND a.name = 'SYSTEM_FUNDING' AND a.currency = cur.c
            )
            """
        )
    )
    conn.execute(
        text(
            """
            INSERT INTO accounts (id, user_id, name, account_type, currency, gl_code, created_at)
            SELECT gen_random_uuid(), NULL, sys_name, 'SYSTEM', cur.c, sys_gl, NOW()
            FROM (
                SELECT DISTINCT currency AS c FROM accounts WHERE account_type = 'SYSTEM'
                UNION
                SELECT unnest(ARRAY['TND', 'USD', 'EUR']) AS c
            ) cur
            CROSS JOIN (
                VALUES ('SYSTEM_FX_FEE_REVENUE', '4000'), ('SYSTEM_DISPUTE_SUSPENSE', NULL)
            ) AS s(sys_name, sys_gl)
            WHERE NOT EXISTS (
                SELECT 1 FROM accounts a
                WHERE a.account_type = 'SYSTEM' AND a.name = s.sys_name AND a.currency = cur.c
            )
            """
        )
    )

    # 2. Post append-only correction entries for any approved deposits (dep-appr:%)
    #    that debited a SYSTEM account other than SYSTEM_FUNDING.
    misattributed = conn.execute(
        text(
            """
            SELECT t.id AS tx_id, le.account_id AS wrong_acct_id, le.amount AS amount, le.currency AS currency
            FROM transactions t
            JOIN ledger_entries le ON le.transaction_id = t.id
            JOIN accounts a ON a.id = le.account_id
            WHERE t.idempotency_key LIKE 'dep-appr:%'
              AND le.amount < 0
              AND a.account_type = 'SYSTEM'
              AND a.name <> 'SYSTEM_FUNDING'
            """
        )
    ).fetchall()

    for row in misattributed:
        idem_key = f"fix-dep-appr:{row.tx_id}"
        exists = conn.execute(
            text(
                "SELECT 1 FROM transactions WHERE idempotency_scope = 'system:migration_0029' AND idempotency_key = :k"
            ),
            {"k": idem_key},
        ).first()
        if exists is not None:
            continue

        funding_id = conn.execute(
            text(
                """
                SELECT id FROM accounts
                WHERE account_type = 'SYSTEM' AND name = 'SYSTEM_FUNDING' AND currency = :ccy
                ORDER BY created_at ASC
                LIMIT 1
                """
            ),
            {"ccy": row.currency},
        ).scalar()
        if funding_id is None:
            continue

        corr_tx_id = uuid.uuid4()
        conn.execute(
            text(
                """
                INSERT INTO transactions (id, idempotency_key, idempotency_scope, original_transaction_id, description, status, created_at)
                VALUES (:id, :k, 'system:migration_0029', NULL, :desc, 'POSTED', NOW())
                """
            ),
            {
                "id": corr_tx_id,
                "k": idem_key,
                "desc": f"Correction for misattributed approved deposit {row.tx_id}",
            },
        )
        # Debit SYSTEM_FUNDING (negative) and credit the wrong SYSTEM account (positive)
        conn.execute(
            text(
                """
                INSERT INTO ledger_entries (transaction_id, account_id, amount, currency, created_at)
                VALUES
                    (:tx_id, :funding_id, :debit_amt, :ccy, NOW()),
                    (:tx_id, :wrong_acct_id, :credit_amt, :ccy, NOW())
                """
            ),
            {
                "tx_id": corr_tx_id,
                "funding_id": funding_id,
                "debit_amt": int(row.amount),
                "wrong_acct_id": row.wrong_acct_id,
                "credit_amt": -int(row.amount),
                "ccy": row.currency,
            },
        )

    # 3. Enforce unique (name, currency) on SYSTEM accounts.
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_accounts_system_name_currency
        ON accounts (name, currency)
        WHERE account_type = 'SYSTEM'
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_accounts_system_name_currency")
