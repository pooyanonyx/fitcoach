"""per-session instructions (program_days.notes)

Revision ID: k3a8c9d06f13
Revises: j2f7b8c95e02
Create Date: 2026-12-21 18:00:00.000000

Additive only: one nullable column.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "k3a8c9d06f13"
down_revision: Union[str, Sequence[str], None] = "j2f7b8c95e02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("program_days", schema=None) as b:
        b.add_column(sa.Column("notes", sa.Text(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("program_days", schema=None) as b:
        b.drop_column("notes")
