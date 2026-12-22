"""permanent personal codes, three-day demo fields

Revision ID: q1b2c3d4e5f6
Revises: p9f3a4b16c58
Create Date: 2026-12-23 10:00:00.000000

Additive and safe: existing rows are kept. Every existing user gets a unique
personal code; existing coach referral codes are reused unchanged.
"""
from alembic import op
import secrets
import sqlalchemy as sa

revision = "q1b2c3d4e5f6"
down_revision = "p9f3a4b16c58"
branch_labels = None
depends_on = None

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _new_code(used: set[str]) -> str:
    while True:
        code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        if code not in used:
            used.add(code)
            return code


def upgrade() -> None:
    with op.batch_alter_table("users") as b:
        b.add_column(sa.Column("personal_code", sa.String(24), nullable=True))
        b.create_index("ix_users_personal_code", ["personal_code"], unique=True)
    with op.batch_alter_table("coaches") as b:
        b.add_column(sa.Column("demo_started_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("demo_expires_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("demo_cleaned_at", sa.DateTime(timezone=True), nullable=True))
        b.add_column(sa.Column("demo_converted_at", sa.DateTime(timezone=True), nullable=True))
        b.create_index("ix_coaches_demo_expires_at", ["demo_expires_at"])
    with op.batch_alter_table("activation_codes") as b:
        b.add_column(sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))

    conn = op.get_bind()
    used: set[str] = {r[0] for r in conn.execute(sa.text(
        "select referral_code from coaches where referral_code is not null"))}
    rows = conn.execute(sa.text(
        "select u.id, u.personal_code, c.id, c.referral_code from users u "
        "left join coaches c on c.user_id = u.id order by u.id")).fetchall()
    for user_id, personal, coach_id, referral in rows:
        code = personal or referral
        if not code:
            code = _new_code(used)
        else:
            used.add(code)
        if personal != code:
            conn.execute(sa.text("update users set personal_code=:c where id=:i"),
                         {"c": code, "i": user_id})
        if coach_id is not None and referral != code:
            conn.execute(sa.text("update coaches set referral_code=:c where id=:i"),
                         {"c": code, "i": coach_id})


def downgrade() -> None:
    raise RuntimeError("Downgrade is not supported for this additive migration; restore from backup.")
