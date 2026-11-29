"""add value_date, eod_runs, balance snapshots, fee_schedules, account_number, and beneficiaries

Revision ID: 0027_eod_fees_iban
Revises: 0026_ml_registry_thresholds
Create Date: 2026-11-29 23:25:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0027_eod_fees_iban"
down_revision = "0026_ml_registry_thresholds"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1.4 Value dates, business calendar, EOD runs & balance snapshots
    op.add_column("transactions", sa.Column("value_date", sa.Date(), nullable=True))
    op.execute("UPDATE transactions SET value_date = (created_at AT TIME ZONE 'UTC')::date WHERE value_date IS NULL")

    op.create_table(
        "business_calendar",
        sa.Column("cal_date", sa.Date(), primary_key=True),
        sa.Column("is_business_day", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("holiday_name", sa.String(length=100), nullable=True),
    )

    op.create_table(
        "eod_runs",
        sa.Column("business_date", sa.Date(), primary_key=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="COMPLETED"),
        sa.Column("trial_balance_ok", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("snapshots_written", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "account_balance_snapshots",
        sa.Column("account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("accounts.id"), primary_key=True),
        sa.Column("business_date", sa.Date(), primary_key=True),
        sa.Column("balance_cents", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # 1.5 Fee schedules
    op.create_table(
        "fee_schedules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("product", sa.String(length=40), nullable=False),
        sa.Column("customer_tier", sa.String(length=20), nullable=False),
        sa.Column("flat_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("bps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("min_cents", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("max_cents", sa.BigInteger(), nullable=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        """
        INSERT INTO fee_schedules (id, product, customer_tier, flat_cents, bps, min_cents, max_cents)
        VALUES
            ('00000000-0000-0000-0000-000000000101', 'FX_TRANSFER', 'TIER_1', 100, 50, 100, 50000),
            ('00000000-0000-0000-0000-000000000102', 'FX_TRANSFER', 'TIER_2', 50, 30, 50, 25000),
            ('00000000-0000-0000-0000-000000000103', 'DOMESTIC_TRANSFER', 'TIER_1', 0, 0, 0, 0)
        ON CONFLICT (id) DO NOTHING
        """
    )

    # 1.6 Account numbers (IBAN) & beneficiaries
    op.add_column("accounts", sa.Column("account_number", sa.String(length=34), nullable=True))
    op.create_unique_constraint("uq_accounts_account_number", "accounts", ["account_number"])

    op.create_table(
        "beneficiaries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("owner_user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("account_number", sa.String(length=34), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cooling_off_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("owner_user_id", "account_number", name="uq_beneficiaries_owner_acct"),
    )


def downgrade() -> None:
    op.drop_table("beneficiaries")
    op.drop_constraint("uq_accounts_account_number", "accounts", type_="unique")
    op.drop_column("accounts", "account_number")
    op.drop_table("fee_schedules")
    op.drop_table("account_balance_snapshots")
    op.drop_table("eod_runs")
    op.drop_table("business_calendar")
    op.drop_column("transactions", "value_date")
