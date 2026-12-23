"""Remove obsolete price and payment settings from app_settings.

Prices now live only in products. Payment simulation is environment-only.
Existing data is not needed; only obsolete configuration rows are removed.

Revision ID: t4a5b6c7d8e9
Revises: s3f4a5b6c7d8
Create Date: 2026-12-23 12:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "t4a5b6c7d8e9"
down_revision = "s3f4a5b6c7d8"
branch_labels = None
depends_on = None

OBSOLETE_KEYS = (
    "price_monthly", "price_yearly",
    "price_credits_5", "price_credits_10", "price_credits_15", "price_credits_20",
    "payment_simulation", "trial_days",
)


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(
        sa.text("DELETE FROM app_settings WHERE key IN :keys").bindparams(
            sa.bindparam("keys", expanding=True)
        ),
        {"keys": list(OBSOLETE_KEYS)},
    )


def downgrade() -> None:
    # Removed obsolete keys are not restored; products remain the price source.
    pass
