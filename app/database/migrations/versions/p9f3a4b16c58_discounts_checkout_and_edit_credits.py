"""discount codes, combined checkout columns, referral buyer reward

Revision ID: p9f3a4b16c58
Revises: o7e2f3b40d57
Create Date: 2026-12-22 18:00:00.000000

Additive and safe for existing data: no existing row is deleted or rewritten.
"""
from alembic import op
import sqlalchemy as sa

revision = "p9f3a4b16c58"
down_revision = "o7e2f3b40d57"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("programs") as b:
        b.add_column(sa.Column("edit_token", sa.String(24), nullable=True))

    op.create_table(
        "discount_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(24), nullable=False, unique=True, index=True),
        sa.Column("kind", sa.String(12), nullable=False, server_default="percent"),
        sa.Column("value", sa.BigInteger(), nullable=False),
        sa.Column("max_uses", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("used_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("applies_to", sa.String(16), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true(), index=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    with op.batch_alter_table("invoices") as b:
        b.add_column(sa.Column("discount_code_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("discount_amount", sa.BigInteger(), nullable=False, server_default="0"))
        b.add_column(sa.Column("referral_code", sa.String(24), nullable=True))
        b.create_foreign_key("fk_invoices_discount_code_id", "discount_codes",
                             ["discount_code_id"], ["id"])
        b.create_index("ix_invoices_discount_code_id", ["discount_code_id"])

    with op.batch_alter_table("referrals") as b:
        b.add_column(sa.Column("referred_reward", sa.Integer(), nullable=False, server_default="0"))

    op.create_table(
        "discount_redemptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("discount_id", sa.Integer(), sa.ForeignKey("discount_codes.id"), nullable=False, index=True),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id"), nullable=False, index=True),
        sa.Column("coach_id", sa.Integer(), sa.ForeignKey("coaches.id"), nullable=False, index=True),
        sa.Column("amount", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("invoice_id", name="uq_discount_redemption_invoice"),
    )


def downgrade() -> None:
    raise RuntimeError("Financial tables are not dropped automatically; restore from backup.")
