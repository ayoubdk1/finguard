"""add model_registry and fraud_thresholds tables for ML governance

Revision ID: 0026_ml_registry_thresholds
Revises: 0025_compliance_kyc_aml
Create Date: 2026-11-29 15:55:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0026_ml_registry_thresholds"
down_revision = "0025_compliance_kyc_aml"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "model_registry",
        sa.Column("version", sa.String(length=40), primary_key=True),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("metrics", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="CANDIDATE"),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("deployed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "fraud_thresholds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version", sa.Integer(), nullable=False, unique=True),
        sa.Column("alert_threshold", sa.Integer(), nullable=False),
        sa.Column("review_threshold", sa.Integer(), nullable=False),
        sa.Column("hold_threshold", sa.Integer(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.execute(
        """
        INSERT INTO fraud_thresholds (id, version, alert_threshold, review_threshold, hold_threshold, active)
        VALUES ('00000000-0000-0000-0000-000000000001', 1, 40, 70, 90, true)
        ON CONFLICT (version) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_table("fraud_thresholds")
    op.drop_table("model_registry")
