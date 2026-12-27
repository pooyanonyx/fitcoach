"""default exercise library: provenance, equipment, instructions, customization flags

Revision ID: h9d5f6a73c80
Revises: g8c4e5f62b79
Create Date: 2026-12-21 13:00:00.000000

Additive only (no data is touched): existing exercises, their media and program references stay as they are.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "h9d5f6a73c80"
down_revision: Union[str, Sequence[str], None] = "g8c4e5f62b79"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("exercises", schema=None) as b:
        b.add_column(sa.Column("source", sa.String(20), nullable=True))
        b.add_column(sa.Column("source_id", sa.String(40), nullable=True))
        b.add_column(sa.Column("name_en", sa.String(120), nullable=True))
        b.add_column(sa.Column("equipment", sa.String(300), nullable=True))
        b.add_column(sa.Column("target_muscle", sa.String(60), nullable=True))
        b.add_column(sa.Column("secondary_muscles", sa.String(300), nullable=True))
        b.add_column(sa.Column("instructions", sa.Text(), nullable=True))
        b.add_column(sa.Column("gif_source_url", sa.String(500), nullable=True))
        b.add_column(sa.Column("customized", sa.String(100), nullable=False, server_default=""))
        b.create_index("ix_exercises_name_en", ["name_en"])
        b.create_unique_constraint("uq_exercise_source", ["source", "source_id"])


def downgrade() -> None:
    raise RuntimeError("Not reversible without losing imported library data; restore from backup.")
