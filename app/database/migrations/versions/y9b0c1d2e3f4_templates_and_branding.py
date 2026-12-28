"""Add reusable plan templates and coach branding fields.

Revision ID: y9b0c1d2e3f4
Revises: x8a9b0c1d2e3

Additive and safe: new columns only with defaults, no existing data is changed.
"""
import sqlalchemy as sa
from alembic import op

revision = "y9b0c1d2e3f4"
down_revision = "x8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "programs",
        sa.Column("is_template", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_programs_is_template", "programs", ["is_template"], if_not_exists=True)

    op.add_column("coaches", sa.Column("logo_path", sa.String(length=300), nullable=True))
    op.add_column("coaches", sa.Column("contact_phone", sa.String(length=32), nullable=True))
    op.add_column("coaches", sa.Column("contact_telegram", sa.String(length=64), nullable=True))
    op.add_column("coaches", sa.Column("contact_instagram", sa.String(length=64), nullable=True))
    op.add_column(
        "coaches",
        sa.Column("brand_color", sa.String(length=16), nullable=False, server_default="teal"),
    )


def downgrade() -> None:
    raise RuntimeError("Downgrade is not supported for this additive migration; restore from backup.")
