from __future__ import annotations

from sqlalchemy import event, inspect
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool


def create_engine(database_url: str, echo: bool = False) -> AsyncEngine:
    kwargs: dict = {"echo": echo}
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite and ":memory:" in database_url:
        # دیتابیس حافظه‌ای (برای تست): همه‌ی درخواست‌ها یک اتصال مشترک دارند.
        kwargs.update(poolclass=StaticPool, connect_args={"check_same_thread": False})
    elif not is_sqlite:
        kwargs["pool_pre_ping"] = True

    engine = create_async_engine(database_url, **kwargs)

    if is_sqlite:

        @event.listens_for(engine.sync_engine, "connect")
        def _enable_sqlite_foreign_keys(dbapi_connection, _record):
            # SQLite به‌طور پیش‌فرض کلیدهای خارجی را اعمال نمی‌کند.
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def database_is_empty(engine: AsyncEngine) -> bool:
    """دیتابیس کاملاً خالی است (هنوز هیچ جدولی ساخته نشده)."""
    async with engine.connect() as conn:
        return await conn.run_sync(lambda sync_conn: not inspect(sync_conn).get_table_names())


async def database_revision(engine: AsyncEngine) -> str | None:
    """Return the current Alembic revision recorded in alembic_version, if any."""
    async with engine.connect() as conn:
        def read(sync_conn) -> str | None:
            db = inspect(sync_conn)
            if not db.has_table("alembic_version"):
                return None
            from sqlalchemy import text
            row = sync_conn.execute(text("SELECT version_num FROM alembic_version")).first()
            return row[0] if row else None

        return await conn.run_sync(read)


async def database_is_migrated(engine: AsyncEngine) -> bool:
    """بررسی می‌کند جدول‌ها و ستون‌های اصلی ساختار نهایی ساخته شده‌اند."""
    async with engine.connect() as conn:
        def ready(sync_conn) -> bool:
            db = inspect(sync_conn)
            return (db.has_table("users") and db.has_table("exercises") and db.has_table("ticket_messages")
                    and db.has_table("credit_entries") and db.has_table("wallets")
                    and db.has_table("wallet_transactions") and db.has_table("referrals")
                    and db.has_table("products") and db.has_table("discount_codes")
                    and db.has_table("discount_redemptions") and db.has_table("export_quotas")
                    and db.has_table("activity_events") and db.has_table("notifications")
                    and db.has_table("plan_link_visits") and db.has_table("training_cycles")
                    and db.has_table("cycle_phases") and db.has_table("cycle_weeks") and any(
                        c["name"] == "public_token" for c in db.get_columns("exercises")) and any(
                        c["name"] == "notes" for c in db.get_columns("program_days")) and any(
                        c["name"] == "share_active_at" for c in db.get_columns("programs")) and any(
                        c["name"] == "athlete_name" for c in db.get_columns("programs")) and any(
                        c["name"] == "wallet_used" for c in db.get_columns("invoices")) and any(
                        c["name"] == "referral_code" for c in db.get_columns("coaches")) and any(
                        c["name"] == "discount_code_id" for c in db.get_columns("invoices")) and any(
                        c["name"] == "referred_reward" for c in db.get_columns("referrals")) and any(
                        c["name"] == "is_template" for c in db.get_columns("programs")) and any(
                        c["name"] == "cycle_id" for c in db.get_columns("programs")) and any(
                        c["name"] == "brand_color" for c in db.get_columns("coaches")))

        return await conn.run_sync(ready)
