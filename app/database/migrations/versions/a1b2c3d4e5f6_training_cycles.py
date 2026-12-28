"""Add professional training cycles (separate from regular plans).

Revision ID: a1b2c3d4e5f6
Revises: z0c1d2e3f4a5

Additive and safe: new cycle tables plus a nullable link from hidden cycle-owned
programs. Existing regular plans and public links keep their data and behavior.
"""
import sqlalchemy as sa
from alembic import op

revision = "a1b2c3d4e5f6"
down_revision = "z0c1d2e3f4a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "training_cycles",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("coach_id", sa.Integer(), sa.ForeignKey("coaches.id"), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("share_token", sa.String(length=32), nullable=True),
        sa.Column("share_active_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("share_token"),
    )
    op.create_index("ix_training_cycles_coach_id", "training_cycles", ["coach_id"], if_not_exists=True)
    op.create_index("ix_training_cycles_request_id", "training_cycles", ["request_id"], if_not_exists=True)
    op.create_index("ix_training_cycles_share_token", "training_cycles", ["share_token"], unique=True, if_not_exists=True)

    op.create_table(
        "cycle_phases",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cycle_id", sa.Integer(), sa.ForeignKey("training_cycles.id"), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False),
        sa.Column("objective", sa.Text(), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_cycle_phases_cycle_id", "cycle_phases", ["cycle_id"], if_not_exists=True)

    op.create_table(
        "cycle_weeks",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("cycle_id", sa.Integer(), sa.ForeignKey("training_cycles.id"), nullable=False),
        sa.Column("phase_id", sa.Integer(), sa.ForeignKey("cycle_phases.id"), nullable=True),
        sa.Column("position", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("title", sa.String(length=80), nullable=False, server_default=""),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("start_date", sa.Date(), nullable=True),
        sa.Column("program_id", sa.Integer(), sa.ForeignKey("programs.id"), nullable=True),
        sa.Column("nutrition_program_id", sa.Integer(), sa.ForeignKey("programs.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_cycle_weeks_cycle_id", "cycle_weeks", ["cycle_id"], if_not_exists=True)
    op.create_index("ix_cycle_weeks_phase_id", "cycle_weeks", ["phase_id"], if_not_exists=True)
    op.create_index("ix_cycle_weeks_program_id", "cycle_weeks", ["program_id"], if_not_exists=True)
    op.create_index("ix_cycle_weeks_nutrition_program_id", "cycle_weeks", ["nutrition_program_id"], if_not_exists=True)

    with op.batch_alter_table("programs", schema=None) as batch:
        batch.add_column(sa.Column("cycle_id", sa.Integer(), nullable=True))
        batch.create_index("ix_programs_cycle_id", ["cycle_id"])
        batch.create_foreign_key("fk_programs_cycle_id_training_cycles", "training_cycles", ["cycle_id"], ["id"])


def downgrade() -> None:
    raise RuntimeError("Downgrade is not supported for this additive migration; restore from backup.")
