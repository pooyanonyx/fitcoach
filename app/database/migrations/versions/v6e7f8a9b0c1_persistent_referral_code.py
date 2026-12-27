"""Persistent referral code (Creator Code style) on user account.

Revision ID: v6e7f8a9b0c1
Revises: t4a5b6c7d8e9
Create Date: 2026-12-24 00:00:00.000000

Additive and safe: existing rows are kept. The new column defaults to NULL,
meaning no saved referral code; purchases continue normally.
"""
from alembic import op
import sqlalchemy as sa

revision = "v6e7f8a9b0c1"
down_revision = "t4a5b6c7d8e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("active_referral_code", sa.String(24), nullable=True))
        b.create_index("ix_users_active_referral_code", ["active_referral_code"])


def downgrade() -> None:
    raise RuntimeError("Downgrade is not supported for this additive migration; restore from backup.")
