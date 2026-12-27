"""daily offline export quota

Revision ID: r2e3f4a5b6c7
Revises: q1b2c3d4e5f6
Create Date: 2026-12-23 12:00:00.000000

Additive and safe: existing rows are kept.
"""
from alembic import op
import sqlalchemy as sa

revision = "r2e3f4a5b6c7"
down_revision = "q1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "export_quotas",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("coach_id", sa.Integer(), sa.ForeignKey("coaches.id"), nullable=False, index=True),
        sa.Column("day", sa.Date(), nullable=False, index=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("kind", sa.String(8), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("coach_id", "day", name="uq_export_quota_coach_day"),
    )


def downgrade() -> None:
    raise RuntimeError("Downgrade is not supported for this additive migration; restore from backup.")
