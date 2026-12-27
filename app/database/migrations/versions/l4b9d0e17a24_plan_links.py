"""workout plan links

Revision ID: l4b9d0e17a24
Revises: k3a8c9d06f13
Create Date: 2026-12-22 09:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "l4b9d0e17a24"
down_revision = "k3a8c9d06f13"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("programs") as b:
        b.add_column(sa.Column("share_token", sa.String(32), nullable=True))
        b.add_column(sa.Column("share_active_at", sa.DateTime(timezone=True), nullable=True))
        b.create_unique_constraint("uq_program_share_token", ["share_token"])


def downgrade() -> None:
    with op.batch_alter_table("programs") as b:
        b.drop_constraint("uq_program_share_token", type_="unique")
        b.drop_column("share_active_at")
        b.drop_column("share_token")
