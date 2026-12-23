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


async def database_is_migrated(engine: AsyncEngine) -> bool:
    """بررسی می‌کند جدول‌های اصلی ساخته شده‌اند (یعنی alembic upgrade head اجرا شده)."""
    async with engine.connect() as conn:
        def ready(sync_conn) -> bool:
            db = inspect(sync_conn)
            return (db.has_table("users") and db.has_table("exercises") and db.has_table("ticket_messages")
                    and db.has_table("credit_entries") and db.has_table("wallets")
                    and db.has_table("wallet_transactions") and db.has_table("referrals")
                    and db.has_table("products") and db.has_table("discount_codes")
                    and db.has_table("discount_redemptions") and db.has_table("export_quotas")
                    and db.has_table("activity_events") and any(
                        c["name"] == "public_token" for c in db.get_columns("exercises")) and any(
                        c["name"] == "notes" for c in db.get_columns("program_days")) and any(
                        c["name"] == "temp" for c in db.get_columns("programs")) and any(
                        c["name"] == "athlete_name" for c in db.get_columns("programs")) and any(
                        c["name"] == "wallet_used" for c in db.get_columns("invoices")) and any(
                        c["name"] == "referral_code" for c in db.get_columns("coaches")) and any(
                        c["name"] == "discount_code_id" for c in db.get_columns("invoices")) and any(
                        c["name"] == "referred_reward" for c in db.get_columns("referrals")))

        return await conn.run_sync(ready)
