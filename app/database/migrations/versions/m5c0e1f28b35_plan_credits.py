"""plan creation credit ledger

Revision ID: m5c0e1f28b35
Revises: l4b9d0e17a24
Create Date: 2026-12-22 10:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "m5c0e1f28b35"
down_revision = "l4b9d0e17a24"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "credit_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("coach_id", sa.Integer(), sa.ForeignKey("coaches.id"), nullable=False, index=True),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("source", sa.String(8), nullable=False),
        sa.Column("ref", sa.String(60), unique=True),
        sa.Column("actor_user_id", sa.Integer()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    # مربیانی که هنوز اشتراک فعال دارند، اعتبار اولیه می‌گیرند تا متوقف نشوند
    op.execute("INSERT INTO credit_entries (coach_id, amount, source, ref, created_at) "
               "SELECT DISTINCT coach_id, 15, 'sub', 'init:' || coach_id, CURRENT_TIMESTAMP "
               "FROM subscriptions WHERE ends_at > CURRENT_TIMESTAMP")


def downgrade() -> None:
    raise RuntimeError("Not reversible without losing credit history; restore from backup.")
