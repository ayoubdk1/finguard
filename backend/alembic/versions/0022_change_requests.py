"""add change_requests table for maker-checker approvals

Revision ID: 0022_change_requests
Revises: 0021_holds_lifecycle_gl
Create Date: 2026-11-29 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0022_change_requests"
down_revision = "0021_holds_lifecycle_gl"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "change_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("type", sa.String(length=48), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("requested_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("approved_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("approved_by IS NULL OR approved_by <> requested_by", name="ck_change_requests_four_eyes"),
    )
    op.create_index("ix_change_requests_status_created", "change_requests", ["status", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_change_requests_status_created", table_name="change_requests")
    op.drop_table("change_requests")
