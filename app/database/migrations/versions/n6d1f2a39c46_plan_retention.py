"""retention flag: only plans created after this migration expire (existing plans are untouched)

Revision ID: n6d1f2a39c46
Revises: m5c0e1f28b35
Create Date: 2026-12-22 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "n6d1f2a39c46"
down_revision = "m5c0e1f28b35"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("programs") as b:
        b.add_column(sa.Column("temp", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("programs") as b:
        b.drop_column("temp")
