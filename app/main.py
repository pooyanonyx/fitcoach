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
    database_is_migrated,
)
from app.logging_config import setup_logging
from app.services import exercise_service, library_service, payment_service, scheduler
from app.services.storage import LocalStorage

log = logging.getLogger("fitcoach")


def _alembic_upgrade(database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    root = Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "app" / "database" / "migrations"))
    command.upgrade(cfg, "head")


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

    if settings.auto_migrate:
        try:
            # در thread جدا چون env.py خودش event loop می‌سازد
            await asyncio.to_thread(_alembic_upgrade, settings.database_url)
        except Exception:
            log.exception("اجرای خودکار مهاجرت ناموفق بود")
            return 1

    engine = create_engine(settings.database_url)
    try:
        if not await database_is_migrated(engine):
            log.error("دیتابیس ساخته یا به‌روز نشده است. دستور «alembic upgrade head» را اجرا کنید.")
            return 1
    except Exception:
        log.exception("اتصال به دیتابیس ناموفق بود")
        return 1

    session_factory = create_session_factory(engine)
    files = LocalStorage(settings.storage_root)
    async with session_factory() as session:
        seeded = await exercise_service.seed_global(session)
        await exercise_service.normalize_groups(session)
        await payment_service.ensure_default_products(session, settings)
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
