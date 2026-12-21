"""public share token for a single exercise's media

Revision ID: i1e6a7b84d91
Revises: h9d5f6a73c80
Create Date: 2026-12-21 14:00:00.000000

Additive only: one nullable column. Tokens are created lazily, when a link is first shared.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "i1e6a7b84d91"
down_revision: Union[str, Sequence[str], None] = "h9d5f6a73c80"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("exercises", schema=None) as b:
        b.add_column(sa.Column("public_token", sa.String(32), nullable=True))
        b.create_unique_constraint("uq_exercise_public_token", ["public_token"])


def downgrade() -> None:
    with op.batch_alter_table("exercises", schema=None) as b:
        b.drop_constraint("uq_exercise_public_token", type_="unique")
        b.drop_column("public_token")
