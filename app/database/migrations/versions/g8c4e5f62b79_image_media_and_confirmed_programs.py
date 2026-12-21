"""exercise image slot (JPG/PNG) + programs.confirmed_at

Revision ID: g8c4e5f62b79
Revises: f7b3d2e41a68
Create Date: 2026-12-21 10:00:00.000000

Additive and data-preserving:
* exercises: image_path / image_file_id / image_size (independent of GIF, video link and MP4).
* programs: confirmed_at. Back-filled for every program that was already past the old build
  step (published/archived, or already named) so nothing existing drops back into "building".
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "g8c4e5f62b79"
down_revision: Union[str, Sequence[str], None] = "f7b3d2e41a68"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("exercises", schema=None) as b:
        b.add_column(sa.Column("image_path", sa.String(300), nullable=True))
        b.add_column(sa.Column("image_file_id", sa.String(300), nullable=True))
        b.add_column(sa.Column("image_size", sa.BigInteger(), nullable=False, server_default="0"))
    with op.batch_alter_table("programs", schema=None) as b:
        b.add_column(sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True))
    op.execute("UPDATE programs SET confirmed_at = COALESCE(published_at, updated_at, created_at) "
               "WHERE status != 'DRAFT' OR title != 'برنامه جدید'")


def downgrade() -> None:
    raise RuntimeError("Not reversible without losing image media and confirmation state; restore from backup.")
