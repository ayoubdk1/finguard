"""add balance_holds, held_transfers, account lifecycle fields, closed-account trigger, and gl_accounts

Revision ID: 0021_holds_lifecycle_gl
Revises: 0020_audit_chain_tx_immutable
Create Date: 2026-11-27 23:45:00.000000
"""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0021_holds_lifecycle_gl"
down_revision = "0020_audit_chain_tx_immutable"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1.3 Chart of accounts (GL)
    op.create_table(
        "gl_accounts",
        sa.Column("code", sa.String(length=16), primary_key=True),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
    )
    op.execute(
        """
        INSERT INTO gl_accounts (code, name, type) VALUES
            ('1000', 'Cash and Funding', 'ASSET'),
            ('1100', 'FX Clearing', 'ASSET'),
            ('2000', 'Customer Deposits', 'LIABILITY'),
            ('4000', 'FX Fee Revenue', 'INCOME')
        ON CONFLICT (code) DO NOTHING
        """
    )

    # 1.2 Account lifecycle metadata + GL code
    op.add_column("accounts", sa.Column("gl_code", sa.String(length=16), sa.ForeignKey("gl_accounts.code"), nullable=True))
    op.add_column("accounts", sa.Column("status_reason", sa.String(length=255), nullable=True))
    op.add_column("accounts", sa.Column("status_changed_by", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("accounts", sa.Column("status_changed_at", sa.DateTime(timezone=True), nullable=True))

    op.execute("ALTER TABLE accounts DROP CONSTRAINT IF EXISTS ck_accounts_status")
    op.execute("ALTER TABLE accounts ADD CONSTRAINT ck_accounts_status CHECK (status IN ('ACTIVE', 'FROZEN', 'DORMANT', 'CLOSED'))")
    op.execute("UPDATE accounts SET gl_code = '2000' WHERE account_type = 'CUSTOMER' AND gl_code IS NULL")
    op.execute("UPDATE accounts SET gl_code = '1000' WHERE name LIKE 'SYSTEM_FUNDING%' AND gl_code IS NULL")
    op.execute("UPDATE accounts SET gl_code = '1100' WHERE name = 'SYSTEM_FX' AND gl_code IS NULL")
    op.execute("UPDATE accounts SET gl_code = '4000' WHERE name = 'SYSTEM_FX_FEE_REVENUE' AND gl_code IS NULL")

    # 1.1 Balance holds & held transfers
    op.create_table(
        "balance_holds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("source_type", sa.String(length=32), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="ACTIVE"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_balance_holds_account_status", "balance_holds", ["account_id", "status"])

    op.create_table(
        "held_transfers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("source_account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("destination_account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("hold_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("balance_holds.id"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("reason_codes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", postgresql.UUID(as_uuid=True), nullable=True),
    )

    # 1.2 DB trigger rejecting ledger inserts to CLOSED accounts
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_closed_account_ledger_insert()
        RETURNS trigger AS $$
        DECLARE
            acct_status VARCHAR(20);
        BEGIN
            SELECT status INTO acct_status FROM accounts WHERE id = NEW.account_id;
            IF acct_status = 'CLOSED' THEN
                RAISE EXCEPTION 'Cannot post ledger entry to CLOSED account %', NEW.account_id;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        DROP TRIGGER IF EXISTS trg_ledger_reject_closed_account ON ledger_entries;
        CREATE TRIGGER trg_ledger_reject_closed_account
        BEFORE INSERT ON ledger_entries
        FOR EACH ROW
        EXECUTE FUNCTION prevent_closed_account_ledger_insert();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ledger_reject_closed_account ON ledger_entries;")
    op.execute("DROP FUNCTION IF EXISTS prevent_closed_account_ledger_insert();")
    op.drop_table("held_transfers")
    op.drop_index("ix_balance_holds_account_status", table_name="balance_holds")
    op.drop_table("balance_holds")
    op.drop_column("accounts", "status_changed_at")
    op.drop_column("accounts", "status_changed_by")
    op.drop_column("accounts", "status_reason")
    op.drop_column("accounts", "gl_code")
    op.drop_table("gl_accounts")
