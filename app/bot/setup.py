from __future__ import annotations

import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import ErrorEvent
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.bot.middlewares.auth import AuthMiddleware
from app.bot.middlewares.dedupe import DuplicateTapMiddleware
from app.bot.middlewares.db_session import DbSessionMiddleware
from app.bot.middlewares.menu_reset import MenuResetMiddleware
from app.bot.middlewares.throttle import ThrottleMiddleware
from app.config import Settings
from app.handlers import common, library, navigation, support
from app.handlers.helpers import is_stale_callback_error
from app.handlers.admin import messages as admin_messages, users as admin_users
from app.handlers.coach import finance as coach_finance, links, nutrition as coach_nutrition, subscription
from app.handlers.admin import finance as admin_finance
from app.handlers.admin import discounts as admin_discounts
from app.services.storage import LocalStorage
from app.handlers.admin import dashboard as admin_dashboard, exercises as admin_exercises
from app.handlers.athlete import dashboard as athlete_dashboard
from app.handlers.coach import dashboard as coach_dashboard

log = logging.getLogger(__name__)

SAFE_ERROR_TEXT = "خطایی رخ داد. لطفاً دوباره تلاش کنید."


def create_bot(settings: Settings, session=None) -> Bot:
    return Bot(
        token=settings.bot_token.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=session,
    )


def create_dispatcher(
    settings: Settings, session_factory: async_sessionmaker[AsyncSession],
    files: LocalStorage | None = None,
) -> Dispatcher:
    # settings و files به‌صورت workflow_data در همه‌ی هندلرها قابل تزریق‌اند.
    dp = Dispatcher(settings=settings, files=files or LocalStorage(settings.storage_root))

    # middleware بیرونی: قبل از فیلترها اجرا می‌شود، چون RoleFilter به نقش نیاز دارد.
    dedupe = DuplicateTapMiddleware()
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(ThrottleMiddleware())
        observer.outer_middleware(dedupe)
        observer.outer_middleware(DbSessionMiddleware(session_factory))
        observer.outer_middleware(AuthMiddleware(settings.admin_ids))
    dp.message.outer_middleware(MenuResetMiddleware())

    # ترتیب مهم است: /start، سپس نقش‌ها، و در آخر پاسخ‌های عمومی.
    dp.include_router(common.build_router())
    dp.include_router(navigation.build_router())
    dp.include_router(support.build_router())
    dp.include_router(subscription.build_router())
    dp.include_router(admin_dashboard.build_router())
    dp.include_router(admin_finance.build_router())
    dp.include_router(admin_discounts.build_router())
    dp.include_router(admin_exercises.build_router())
    dp.include_router(coach_dashboard.build_router())
    dp.include_router(athlete_dashboard.build_router())
    dp.include_router(library.build_router())
    dp.include_router(admin_users.build_router())
    dp.include_router(admin_messages.build_router())
    dp.include_router(coach_finance.build_router())
    dp.include_router(links.build_router())
    dp.include_router(coach_nutrition.build_router())
    dp.include_router(common.build_code_router())
    dp.include_router(common.build_fallback_router())

    @dp.error()
    async def on_error(event: ErrorEvent) -> bool:
        # کلیک روی دکمه‌ی منقضی‌شده خطای برنامه نیست؛ تلگرام پاسخ به آن را نمی‌پذیرد.
        if is_stale_callback_error(event.exception):
            cb = event.update.callback_query
            user_id = cb.from_user.id if cb and cb.from_user else "?"
            log.info("کلیک روی دکمه‌ی قدیمی ربات نادیده گرفته شد | update=%s | user=%s",
                     event.update.update_id, user_id)
            return True
        # جزئیات خطا فقط در لاگ؛ به کاربر پیام عمومی و بی‌خطر می‌رسد.
        log.error("خطا در پردازش آپدیت", exc_info=event.exception)
        message = event.update.message
        if event.update.callback_query is not None:
            try:
                await event.update.callback_query.answer(SAFE_ERROR_TEXT, show_alert=True)
            except Exception:  # noqa: BLE001
                pass
        if message is not None:
            try:
                await message.answer(SAFE_ERROR_TEXT)
            except Exception:  # noqa: BLE001
                log.exception("ارسال پیام خطا به کاربر ناموفق بود")
        return True

    return dp
