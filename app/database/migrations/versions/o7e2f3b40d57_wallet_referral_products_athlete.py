"""wallet, referral, credit packages and athlete info on programs

Revision ID: o7e2f3b40d57
Revises: n6d1f2a39c46
Create Date: 2026-12-22 16:00:00.000000

Additive and safe for existing data: no existing row is deleted or rewritten.
"""
from alembic import op
import sqlalchemy as sa

revision = "o7e2f3b40d57"
down_revision = "n6d1f2a39c46"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("kind", sa.String(16), nullable=False, index=True),
        sa.Column("title", sa.String(120), nullable=False),
        sa.Column("plan", sa.String(24), nullable=True),
        sa.Column("credits", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("price", sa.BigInteger(), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    with op.batch_alter_table("coaches") as b:
        b.add_column(sa.Column("referral_code", sa.String(24), nullable=True))
        b.create_unique_constraint("uq_coaches_referral_code", ["referral_code"])

    with op.batch_alter_table("programs") as b:
        b.add_column(sa.Column("athlete_name", sa.String(120), nullable=True))
        b.add_column(sa.Column("athlete_weight", sa.String(20), nullable=True))
        b.add_column(sa.Column("athlete_height", sa.String(20), nullable=True))
        b.add_column(sa.Column("athlete_notes", sa.Text(), nullable=True))

    with op.batch_alter_table("invoices") as b:
        b.add_column(sa.Column("product_id", sa.Integer(), nullable=True))
        b.add_column(sa.Column("credits", sa.Integer(), nullable=False, server_default="0"))
        b.add_column(sa.Column("original_amount", sa.BigInteger(), nullable=True))
        b.add_column(sa.Column("wallet_used", sa.BigInteger(), nullable=False, server_default="0"))
        b.create_foreign_key("fk_invoices_product_id_products", "products", ["product_id"], ["id"])
        b.create_index("ix_invoices_product_id", ["product_id"])

    op.create_table(
        "wallets",
        sa.Column("coach_id", sa.Integer(), sa.ForeignKey("coaches.id"), primary_key=True),
        sa.Column("balance", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "wallet_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("coach_id", sa.Integer(), sa.ForeignKey("coaches.id"), nullable=False, index=True),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("balance_before", sa.BigInteger(), nullable=False),
        sa.Column("balance_after", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False, index=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="COMPLETED"),
        sa.Column("ref", sa.String(100), nullable=True, unique=True),
        sa.Column("description", sa.String(300), nullable=False, server_default=""),
        sa.Column("invoice_id", sa.Integer(), sa.ForeignKey("invoices.id"), nullable=True, index=True),
        sa.Column("referral_id", sa.Integer(), nullable=True, index=True),
        sa.Column("actor_user_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, index=True),
    )

    op.create_table(
        "referrals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("referrer_coach_id", sa.Integer(), sa.ForeignKey("coaches.id"), nullable=False, index=True),
        sa.Column("referred_user_id", sa.Integer(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("code", sa.String(24), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING", index=True),
        sa.Column("first_invoice_id", sa.Integer(), sa.ForeignKey("invoices.id"), nullable=True, index=True),
        sa.Column("reward_amount", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("qualified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("referred_user_id", name="uq_referral_referred_user"),
    )


def downgrade() -> None:
    # داده‌های مالی حذف نمی‌شوند؛ بازگشت فقط با بازیابی از بکاپ مجاز است.
    raise RuntimeError("Financial tables are not dropped automatically; restore from backup.")
