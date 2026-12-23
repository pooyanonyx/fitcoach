"""محیط Alembic (async). آدرس دیتابیس از تنظیمات برنامه (DATABASE_URL) خوانده می‌شود."""
import asyncio
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

import app.database.models  # noqa: F401  (ثبت مدل‌ها روی metadata)
from app.config import Settings
from app.database.base import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata
# Session-level PostgreSQL advisory lock key shared by all app hosts.
ADVISORY_LOCK_KEY = int.from_bytes(b"fitcoach", "big")


def _url() -> str:
    # main.py passes the validated DATABASE_URL through config.attributes.
    return config.attributes.get("database_url") or Settings().database_url


def run_migrations_offline() -> None:
    context.configure(
        url=_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run(connection: Connection) -> None:
    context.configure(
        connection=connection, target_metadata=target_metadata, render_as_batch=True
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(_url(), poolclass=pool.NullPool)
    try:
        async with engine.connect() as connection:
            is_postgres = connection.dialect.name == "postgresql"
            if is_postgres:
                # Several hosts can start at the same time; only one may migrate.
                await connection.execute(text("SELECT pg_advisory_lock(:key)"), {"key": ADVISORY_LOCK_KEY})
                await connection.commit()
            try:
                await connection.run_sync(_do_run)
            finally:
                if is_postgres:
                    try:
                        await connection.rollback()
                        await connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": ADVISORY_LOCK_KEY})
                        await connection.commit()
                    except Exception:  # noqa: BLE001 (closing the connection also releases the lock)
                        pass
    finally:
        await engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    asyncio.run(run_migrations_online())
