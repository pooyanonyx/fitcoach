"""flat programs (optional item details) + separate GIF / video-link / MP4 media

Revision ID: f7b3d2e41a68
Revises: e5a1c7b90f21
Create Date: 2026-12-20 23:30:00.000000

Additive and data-preserving (nothing is dropped):
* exercises: new gif_* / video_* columns, back-filled from the legacy single-media columns
  (the legacy media_* columns are kept untouched).
* program_items: gets program_id (back-filled through its legacy day), global per-program
  positions, and optional sets/reps/rest/notes. Legacy program_days rows are kept.
* workout_logs: day_id becomes optional (flat programs are logged per program).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "f7b3d2e41a68"
down_revision: Union[str, Sequence[str], None] = "e5a1c7b90f21"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ---- exercises: independent media slots ----
    with op.batch_alter_table("exercises", schema=None) as b:
        b.add_column(sa.Column("gif_path", sa.String(300), nullable=True))
        b.add_column(sa.Column("gif_file_id", sa.String(300), nullable=True))
        b.add_column(sa.Column("gif_size", sa.BigInteger(), nullable=False, server_default="0"))
        b.add_column(sa.Column("video_url", sa.String(500), nullable=True))
        b.add_column(sa.Column("video_path", sa.String(300), nullable=True))
        b.add_column(sa.Column("video_file_id", sa.String(300), nullable=True))
        b.add_column(sa.Column("video_size", sa.BigInteger(), nullable=False, server_default="0"))
    op.execute("UPDATE exercises SET gif_path = media_path, gif_file_id = media_file_id, "
               "gif_size = COALESCE(media_size, 0) WHERE media_type = 'GIF'")
    op.execute("UPDATE exercises SET video_path = media_path, video_file_id = media_file_id, "
               "video_size = COALESCE(media_size, 0) WHERE media_type = 'MP4'")
    op.execute("UPDATE exercises SET video_url = media_url WHERE media_type = 'URL'")

    # ---- program_items: owned directly by the program ----
    with op.batch_alter_table("program_items", schema=None) as b:
        b.add_column(sa.Column("program_id", sa.Integer(), nullable=True))
    op.execute("UPDATE program_items SET program_id = "
               "(SELECT program_id FROM program_days WHERE program_days.id = program_items.day_id) "
               "WHERE program_id IS NULL")
    conn = op.get_bind()
    rows = conn.execute(sa.text(
        "SELECT i.id, i.program_id FROM program_items i "
        "LEFT JOIN program_days d ON d.id = i.day_id "
        "ORDER BY i.program_id, COALESCE(d.position, 0), i.position, i.id")).fetchall()
    counters: dict[int, int] = {}
    for item_id, program_id in rows:
        counters[program_id] = counters.get(program_id, 0) + 1
        conn.execute(sa.text("UPDATE program_items SET position = :pos WHERE id = :id"),
                     {"pos": counters[program_id], "id": item_id})
    with op.batch_alter_table("program_items", schema=None) as b:
        b.alter_column("program_id", existing_type=sa.Integer(), nullable=False)
        b.alter_column("day_id", existing_type=sa.Integer(), nullable=True)
        b.alter_column("sets", existing_type=sa.Integer(), nullable=True)
        b.alter_column("reps", existing_type=sa.String(20), type_=sa.String(40), nullable=True)
        b.alter_column("notes", existing_type=sa.String(300), type_=sa.Text(), nullable=True)
        b.create_index(b.f("ix_program_items_program_id"), ["program_id"], unique=False)
        b.create_foreign_key(b.f("fk_program_items_program_id_programs"), "programs", ["program_id"], ["id"])

    # ---- workout_logs: whole-program completion ----
    with op.batch_alter_table("workout_logs", schema=None) as b:
        b.alter_column("day_id", existing_type=sa.Integer(), nullable=True)
        b.alter_column("day_title", existing_type=sa.String(80), type_=sa.String(120), existing_nullable=False)


def downgrade() -> None:
    raise RuntimeError(
        "This migration restructures programs and media and cannot be reversed safely "
        "(flat programs and independent media slots have no equivalent in the old schema). "
        "Restore from a database backup instead."
    )
