"""add KYC customers/documents/limit_profiles, held_transfers.hold_type, and AML alerts/cases

Revision ID: 0025_compliance_kyc_aml
Revises: 0024_disputes_recon_fx_quotes
Create Date: 2026-11-29 15:25:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0025_compliance_kyc_aml"
down_revision = "0024_disputes_recon_fx_quotes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS ck_users_role_allowed")
    op.execute("ALTER TABLE users ADD CONSTRAINT ck_users_role_allowed CHECK (role IN ('CUSTOMER', 'ADMIN', 'FRAUD_ANALYST', 'AUDITOR', 'COMPLIANCE_OFFICER'))")
    op.create_table(
        "limit_profiles",
        sa.Column("kyc_tier", sa.String(length=20), primary_key=True),
        sa.Column("single_tx_limit_cents", sa.BigInteger(), nullable=False),
        sa.Column("daily_limit_cents", sa.BigInteger(), nullable=False),
    )
    op.execute(
        """
        INSERT INTO limit_profiles (kyc_tier, single_tx_limit_cents, daily_limit_cents) VALUES
            ('TIER_1', 100000, 300000),
            ('TIER_2', 500000, 1500000),
            ('TIER_3', 2000000, 5000000)
        ON CONFLICT (kyc_tier) DO NOTHING
        """
    )

    op.create_table(
        "customers",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False, unique=True),
        sa.Column("legal_name", sa.String(length=160), nullable=False),
        sa.Column("dob", sa.Date(), nullable=False),
        sa.Column("nationality", sa.String(length=3), nullable=False),
        sa.Column("national_id_encrypted", sa.String(length=512), nullable=False),
        sa.Column("address_encrypted", sa.String(length=512), nullable=True),
        sa.Column("kyc_status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("kyc_tier", sa.String(length=20), sa.ForeignKey("limit_profiles.kyc_tier"), nullable=False, server_default="TIER_1"),
        sa.Column("risk_rating", sa.String(length=16), nullable=False, server_default="LOW"),
        sa.Column("next_review_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "kyc_documents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("customer_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("customers.id"), nullable=False),
        sa.Column("doc_type", sa.String(length=40), nullable=False),
        sa.Column("storage_ref", sa.String(length=255), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("verified_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("expires_at", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.add_column("held_transfers", sa.Column("hold_type", sa.String(length=20), nullable=False, server_default="FRAUD"))

    op.create_table(
        "aml_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("accounts.id"), nullable=False),
        sa.Column("scenario", sa.String(length=40), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="OPEN"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "aml_cases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("alert_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("aml_alerts.id"), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="OPEN"),
        sa.Column("assigned_to", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("narrative", sa.String(length=1000), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("aml_cases")
    op.drop_table("aml_alerts")
    op.drop_column("held_transfers", "hold_type")
    op.drop_table("kyc_documents")
    op.drop_table("customers")
    op.drop_table("limit_profiles")
