"""Add plan link visit stats and notification outbox.

Revision ID: z0c1d2e3f4a5
Revises: y9b0c1d2e3f4

Additive and safe: two new tables only; no existing table or row is changed.
"""
import sqlalchemy as sa
from alembic import op

revision = "z0c1d2e3f4a5"
down_revision = "y9b0c1d2e3f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("dedupe_key", sa.String(length=180), nullable=True),
        sa.Column("recipient_telegram_id", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False, server_default="PENDING"),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_notifications_dedupe_key", "notifications", ["dedupe_key"], unique=True, if_not_exists=True)
    op.create_index("ix_notifications_recipient_telegram_id", "notifications", ["recipient_telegram_id"], if_not_exists=True)
    op.create_index("ix_notifications_kind", "notifications", ["kind"], if_not_exists=True)
    op.create_index("ix_notifications_status", "notifications", ["status"], if_not_exists=True)
    op.create_index("ix_notifications_next_attempt_at", "notifications", ["next_attempt_at"], if_not_exists=True)
    op.create_index("ix_notifications_created_at", "notifications", ["created_at"], if_not_exists=True)

    op.create_table(
        "plan_link_visits",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("coach_id", sa.Integer(), sa.ForeignKey("coaches.id"), nullable=False),
        sa.Column("program_id", sa.Integer(), sa.ForeignKey("programs.id"), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint("program_id", "day", name="uq_plan_link_visit_program_day"),
    )
    op.create_index("ix_plan_link_visits_coach_id", "plan_link_visits", ["coach_id"], if_not_exists=True)
    op.create_index("ix_plan_link_visits_program_id", "plan_link_visits", ["program_id"], if_not_exists=True)
    op.create_index("ix_plan_link_visits_day", "plan_link_visits", ["day"], if_not_exists=True)


def downgrade() -> None:
    raise RuntimeError("Downgrade is not supported for this additive migration; restore from backup.")
