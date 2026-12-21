"""programs.athlete_id optional (standalone coach-owned programs)

Revision ID: e5a1c7b90f21
Revises: d022895616d7
Create Date: 2026-12-20 22:30:00.000000

Non-destructive: only relaxes NOT NULL. Existing programs keep their athlete link.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "e5a1c7b90f21"
down_revision: Union[str, Sequence[str], None] = "d022895616d7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("programs", schema=None) as batch_op:
        batch_op.alter_column("athlete_id", existing_type=sa.Integer(), nullable=True)


def downgrade() -> None:
    # بازگشت فقط وقتی امن است که برنامه‌ی مستقل وجود نداشته باشد؛ هیچ داده‌ای حذف یا ساختگی ساخته نمی‌شود.
    conn = op.get_bind()
    n = conn.execute(sa.text("SELECT COUNT(*) FROM programs WHERE athlete_id IS NULL")).scalar_one()
    if n:
        raise RuntimeError(
            f"{n} standalone program(s) exist; downgrade would require inventing athletes. "
            "Assign or export/delete them first."
        )
    with op.batch_alter_table("programs", schema=None) as batch_op:
        batch_op.alter_column("athlete_id", existing_type=sa.Integer(), nullable=False)
