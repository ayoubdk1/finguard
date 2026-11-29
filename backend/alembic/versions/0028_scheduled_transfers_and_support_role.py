"""add scheduled_transfers table and SUPPORT role to ck_users_role_allowed

Revision ID: 0028_scheduled_and_support
Revises: 0027_eod_fees_iban
Create Date: 2026-11-29 23:40:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0028_scheduled_and_support"
down_revision = "0027_eod_fees_iban"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_role_allowed")
    op.execute(
        "ALTER TABLE users ADD CONSTRAINT ck_users_role_allowed "
        "CHECK (role IN ('CUSTOMER', 'ADMIN', 'FRAUD_ANALYST', 'AUDITOR', 'COMPLIANCE_OFFICER', 'SUPPORT'))"
    )
    op.create_table(
        "scheduled_transfers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("source_account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("destination_account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("schedule_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="SCHEDULED"),
        sa.Column("executed_tx_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("transactions.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_scheduled_transfers_due", "scheduled_transfers", ["status", "schedule_date"])


def downgrade() -> None:
    op.drop_index("ix_scheduled_transfers_due", table_name="scheduled_transfers")
    op.drop_table("scheduled_transfers")
