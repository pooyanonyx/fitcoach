from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from pathlib import Path

from aiogram.types import MenuButtonWebApp, WebAppInfo
from pydantic import ValidationError

from app import public_web
from app.bot.setup import create_bot, create_dispatcher
from app.config import ConfigError, Settings
from app.database.connection import (
    create_engine,
    create_session_factory,
    database_is_empty,
    database_is_migrated,
    database_revision,
)
from app.database.migration_guard import (
    DestructiveMigrationPending,
    MigrationSafetyError,
    alembic_config,
    backup_database,
    check_existing_database,
    discard_sqlite_database,
    expected_head,
    migration_lock,
    read_database_revision,
    restore_sqlite_database,
)
from app.logging_config import setup_logging
from app.services import exercise_service, library_service, payment_service, scheduler
from app.services.storage import LocalStorage

log = logging.getLogger("fitcoach")


def _alembic_upgrade(
    database_url: str,
    *,
    backup_dir: Path | None = None,
    allow_destructive: bool = False,
) -> None:
    """Initialize an empty database or upgrade an existing one to head.

    Existing databases are checked first. Destructive pending migrations need
    ``allow_destructive=True`` (from ALLOW_DESTRUCTIVE_MIGRATIONS) or a manual
    ``alembic upgrade head``. An existing SQLite database is copied to
    ``backup_dir`` before it is upgraded.
    """
    from alembic import command

    cfg = alembic_config(database_url)
    with migration_lock(database_url):
        has_tables, current = asyncio.run(read_database_revision(database_url))
        if not has_tables:
            # Completely fresh database: build the full latest schema from the chain.
            try:
                command.upgrade(cfg, "head")
            except Exception:
                # A half-created fresh SQLite file would block the next start.
                if discard_sqlite_database(database_url):
                    log.error("ساخت اولیه‌ی دیتابیس ناموفق بود؛ فایل ناقص پاک شد تا شروع بعدی دوباره تلاش کند.")
                raise
            return
        current, pending = check_existing_database(
            database_url, allow_destructive=allow_destructive
        )
        if not pending:
            return
        saved = None
        if backup_dir is not None:
            saved = backup_database(database_url, backup_dir)
            if saved is not None:
                log.info("بکاپ پیش از مهاجرت ساخته شد: %s", saved)
            else:
                log.warning(
                    "بکاپ خودکار انجام نشد (pg_dump در دسترس نیست یا مسیر SQLite حافظه‌ای است). "
                    "برای PostgreSQL قبل از مهاجرت pg_dump بگیرید."
                )
        log.info("اجرای مهاجرت دیتابیس | از %s به head | %d مهاجرت", current, len(pending))
        try:
            command.upgrade(cfg, "head")
        except Exception:
            # SQLite DDL is not transactional, so restore the pre-upgrade copy.
            # PostgreSQL rolls back its migration transaction itself.
            if saved is not None and saved.suffix == ".sqlite3":
                try:
                    restored = restore_sqlite_database(saved, database_url)
                except Exception:  # noqa: BLE001
                    restored = False
                    log.exception("بازگردانی بکاپ SQLite ناموفق بود")
                if restored:
                    log.error("مهاجرت ناموفق بود؛ دیتابیس از بکاپ پیش از مهاجرت برگشت: %s", saved)
                else:
                    log.critical(
                        "مهاجرت ناموفق بود و بازگردانی خودکار انجام نشد. دیتابیس ممکن است ناقص باشد؛ "
                        "برنامه را شروع نکنید و از بکاپ بازیابی کنید: %s", saved,
                    )
            raise


async def run() -> int:
    try:
        settings = Settings()
        settings.ensure_valid()
    except ValidationError as exc:
        print("❌ تنظیمات نامعتبر است:\n" + "\n".join(e["msg"] for e in exc.errors()))
        return 1
    except ConfigError as exc:
        print(f"❌ تنظیمات ناقص است. فایل .env را بررسی کنید:\n{exc}")
        return 1

    setup_logging(settings.log_level, settings.storage_root / "logs")
    log.info("شروع برنامه | env=%s", settings.app_env)

    engine = create_engine(settings.database_url)
    try:
        empty = await database_is_empty(engine)
        backup_dir = settings.storage_root / "backups"
        if settings.auto_migrate or empty:
            # در thread جدا چون env.py خودش event loop می‌سازد.
            # دیتابیس خالی تازه خودکار ساخته می‌شود؛ دیتابیس موجود فقط با
            # مهاجرت‌های غیرمخرب و پس از بکاپ (SQLite) به‌روز می‌شود.
            await asyncio.to_thread(
                _alembic_upgrade,
                settings.database_url,
                backup_dir=None if empty else backup_dir,
                allow_destructive=settings.allow_destructive_migrations,
            )
        if not await database_is_migrated(engine):
            log.error("دیتابیس ساخته یا به‌روز نشده است. دستور «alembic upgrade head» را اجرا کنید.")
            return 1
        current = await database_revision(engine)
        head = await asyncio.to_thread(expected_head, settings.database_url)
        if current != head:
            log.error(
                "نسخه‌ی دیتابیس (%s) با آخرین مهاجرت (%s) یکی نیست. "
                "ابتدا بکاپ بگیرید و سپس «alembic upgrade head» را اجرا کنید.",
                current or "ندارد", head,
            )
            return 1
    except DestructiveMigrationPending as exc:
        log.error("مهاجرت مخرب خودکار متوقف شد: %s", exc)
        log.error(
            "ابتدا از دیتابیس بکاپ بگیرید، سپس «alembic upgrade head» را دستی اجرا کنید "
            "یا ALLOW_DESTRUCTIVE_MIGRATIONS=true را موقتاً روشن کنید."
        )
        return 1
    except MigrationSafetyError as exc:
        log.error("بررسی ایمنی دیتابیس متوقف شد: %s", exc)
        return 1
    except Exception:
        log.exception("ساخت یا اتصال به دیتابیس ناموفق بود؛ اگر داده دارید از بکاپ بازیابی کنید")
        return 1

    session_factory = create_session_factory(engine)
    files = LocalStorage(settings.storage_root)
    async with session_factory() as session:
        seeded = await exercise_service.seed_global(session)
        await exercise_service.normalize_groups(session)
        await payment_service.ensure_default_products(session)
        fixed, broken = await library_service.repair_local_gifs(session, files)
        if fixed or broken:
            log.warning("GIFهای ناقص: %d برای دانلود مجدد، %d آپلود ادمین نیازمند بارگذاری دوباره", fixed, broken)
        await session.commit()
    if seeded:
        log.info("کتابخانه‌ی عمومی حرکات با %d حرکت ساخته شد", seeded)
    mirror_task = None
    if settings.default_library_enabled:
        try:
            async with session_factory() as session:
                report = await library_service.sync_default_library(session)
                await session.commit()
            log.info("کتابخانه‌ی پیش‌فرض همگام شد | %s", report.summary())
            if settings.library_mirror_gifs:
                mirror_task = asyncio.create_task(library_service.mirror_in_background(session_factory, files))
        except Exception:  # noqa: BLE001 (کتابخانه‌ی پیش‌فرض نباید راه‌اندازی ربات را متوقف کند)
            log.exception("همگام‌سازی کتابخانه‌ی پیش‌فرض ناموفق بود؛ ربات با حرکات موجود ادامه می‌دهد")

    bot = create_bot(settings)
    dp = create_dispatcher(settings, session_factory, files)
    # دکمه‌ی «باز کردن Fit Coach» در کیبوردهای Reply هم نمایش داده شود.
    from app.bot.keyboards import menus as _menus
    _menus.DEFAULT_APP_URL = settings.public_base_url or ""
    task = web_runner = None
    try:
        me = await bot.get_me()
        log.info("ربات آماده است | @%s | ادمین‌ها: %d", me.username, len(settings.admin_ids))
        task = asyncio.create_task(scheduler.run_forever(bot, session_factory, settings, files))
        if settings.public_base_url:
            try:
                web_runner = await public_web.start(settings.public_base_url, settings.public_port,
                                                    session_factory, files, bot, settings)
                await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(
                    text="Fit Coach", web_app=WebAppInfo(url=f"{settings.public_base_url}/app")))   # روش ۱: Menu Button
                log.info("وب‌سرور روشن است | پورت %d", settings.public_port)
            except OSError:
                log.exception("پورت %d باز نشد؛ وب‌سرور خاموش ماند", settings.public_port)
        await dp.start_polling(bot)
    finally:
        if web_runner:
            await public_web.stop(web_runner)
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        if mirror_task:
            mirror_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await mirror_task
        await bot.session.close()
        await engine.dispose()
        log.info("برنامه متوقف شد")
    return 0


def main() -> None:
    try:
        sys.exit(asyncio.run(run()))
    except KeyboardInterrupt:
        print("خروج...")
