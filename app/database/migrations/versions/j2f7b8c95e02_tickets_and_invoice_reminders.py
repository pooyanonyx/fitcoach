"""support tickets, text receipts and invoice reminders

Revision ID: j2f7b8c95e02
Revises: i1e6a7b84d91
Create Date: 2026-12-21 15:00:00.000000

Additive only: existing rows are not changed.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "j2f7b8c95e02"
down_revision: Union[str, Sequence[str], None] = "i1e6a7b84d91"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("invoices", schema=None) as b:
        b.add_column(sa.Column("receipt_text", sa.String(1000), nullable=True))
        b.add_column(sa.Column("expiry_reminded", sa.Boolean(), nullable=False, server_default=sa.false()))
        b.add_column(sa.Column("admin_reminded", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table(
        "tickets",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.String(8), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("closed_at", sa.DateTime(timezone=True)),
        sa.Column("closed_by_user_id", sa.Integer(), sa.ForeignKey("users.id")),
    )
    op.create_index("ix_tickets_user_id", "tickets", ["user_id"])
    op.create_index("ix_tickets_status", "tickets", ["status"])
    op.create_index("uq_tickets_one_open", "tickets", ["user_id"], unique=True,
                    sqlite_where=sa.text("status = 'OPEN'"), postgresql_where=sa.text("status = 'OPEN'"))
    op.create_table(
        "ticket_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ticket_id", sa.Integer(), sa.ForeignKey("tickets.id"), nullable=False),
        sa.Column("sender_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("from_admin", sa.Boolean(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("photo_file_id", sa.String(300)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ticket_messages_ticket_id", "ticket_messages", ["ticket_id"])


def downgrade() -> None:
    raise RuntimeError("Not reversible without losing ticket history; restore from backup.")
