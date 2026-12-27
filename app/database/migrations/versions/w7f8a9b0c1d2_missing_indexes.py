"""Create two indexes that the models declare but no migration ever created.

Revision ID: w7f8a9b0c1d2
Revises: v6e7f8a9b0c1

Additive and safe: indexes only, no data or column changes.
"""
from alembic import op

revision = "w7f8a9b0c1d2"
down_revision = "v6e7f8a9b0c1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index("ix_activity_events_created_at", "activity_events", ["created_at"], if_not_exists=True)
    op.create_index("ix_products_active", "products", ["active"], if_not_exists=True)


def downgrade() -> None:
    op.drop_index("ix_products_active", "products", if_exists=True)
    op.drop_index("ix_activity_events_created_at", "activity_events", if_exists=True)
