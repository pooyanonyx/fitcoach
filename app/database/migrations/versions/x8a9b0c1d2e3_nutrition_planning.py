"""Add nutrition planning tables linked to client plans.

Revision ID: x8a9b0c1d2e3
Revises: w7f8a9b0c1d2

Additive and safe: new tables only, no existing data is changed.
"""
import sqlalchemy as sa
from alembic import op

revision = "x8a9b0c1d2e3"
down_revision = "w7f8a9b0c1d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "program_nutrition",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("program_id", sa.Integer(), sa.ForeignKey("programs.id"), nullable=False),
        sa.Column("title", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("goal", sa.String(length=24), nullable=True),
        sa.Column("daily_calories", sa.Integer(), nullable=True),
        sa.Column("protein_g", sa.Float(), nullable=True),
        sa.Column("carbs_g", sa.Float(), nullable=True),
        sa.Column("fat_g", sa.Float(), nullable=True),
        sa.Column("fiber_g", sa.Float(), nullable=True),
        sa.Column("water_ml", sa.Integer(), nullable=True),
        sa.Column("guidelines", sa.Text(), nullable=True),
        sa.Column("allergies", sa.Text(), nullable=True),
        sa.Column("supplements", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("program_id", name="uq_program_nutrition_program_id"),
    )
    op.create_index("ix_program_nutrition_program_id", "program_nutrition", ["program_id"], if_not_exists=True)

    op.create_table(
        "nutrition_meals",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("nutrition_id", sa.Integer(), sa.ForeignKey("program_nutrition.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("title", sa.String(length=80), nullable=False),
        sa.Column("meal_time", sa.String(length=20), nullable=True),
        sa.Column("notes", sa.String(length=500), nullable=True),
        sa.Column("target_calories", sa.Integer(), nullable=True),
        sa.Column("target_protein_g", sa.Float(), nullable=True),
        sa.Column("target_carbs_g", sa.Float(), nullable=True),
        sa.Column("target_fat_g", sa.Float(), nullable=True),
    )
    op.create_index("ix_nutrition_meals_nutrition_id", "nutrition_meals", ["nutrition_id"], if_not_exists=True)

    op.create_table(
        "nutrition_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("meal_id", sa.Integer(), sa.ForeignKey("nutrition_meals.id"), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("food_name", sa.String(length=160), nullable=False),
        sa.Column("amount", sa.String(length=60), nullable=True),
        sa.Column("calories", sa.Float(), nullable=True),
        sa.Column("protein_g", sa.Float(), nullable=True),
        sa.Column("carbs_g", sa.Float(), nullable=True),
        sa.Column("fat_g", sa.Float(), nullable=True),
        sa.Column("substitute", sa.String(length=160), nullable=True),
        sa.Column("notes", sa.String(length=300), nullable=True),
    )
    op.create_index("ix_nutrition_items_meal_id", "nutrition_items", ["meal_id"], if_not_exists=True)


def downgrade() -> None:
    op.drop_index("ix_nutrition_items_meal_id", table_name="nutrition_items", if_exists=True)
    op.drop_table("nutrition_items")
    op.drop_index("ix_nutrition_meals_nutrition_id", table_name="nutrition_meals", if_exists=True)
    op.drop_table("nutrition_meals")
    op.drop_index("ix_program_nutrition_program_id", table_name="program_nutrition", if_exists=True)
    op.drop_table("program_nutrition")
