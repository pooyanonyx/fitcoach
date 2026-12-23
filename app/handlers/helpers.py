from __future__ import annotations

import logging

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Athlete, Coach
from app.security.authorization import AuthContext

log = logging.getLogger(__name__)
PER_PAGE = 8

BTN_CANCEL = "❌ انصراف"


OPEN_APP_TEXT = "🏋️ باز کردن Fit Coach"


def app_row(public_base_url: str) -> list[InlineKeyboardButton]:
    """دکمه‌ی باز کردن Mini App؛ اگر آدرس وب تنظیم نشده باشد خالی است."""
    base = (public_base_url or "").rstrip("/")
    if not base:
        return []
    return [InlineKeyboardButton(text=OPEN_APP_TEXT, web_app=WebAppInfo(url=f"{base}/app"))]


def app_kb(public_base_url: str) -> InlineKeyboardMarkup | None:
    row = app_row(public_base_url)
    return kb([row]) if row else None


def btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data[:64])


def kb(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def pager(prefix: str, page: int, total: int, per: int = PER_PAGE) -> list[InlineKeyboardButton]:
    """prefix مثل 'adm:cl' → دکمه‌های «قبلی/بعدی» با داده‌ی prefix:page."""
    row = []
    if page > 0:
        row.append(btn("◀️ قبلی", f"{prefix}:{page - 1}"))
    if (page + 1) * per < total:
        row.append(btn("بعدی ▶️", f"{prefix}:{page + 1}"))
    return row


def is_stale_callback_error(exc: BaseException) -> bool:
    """خطای تلگرام وقتی کاربر روی دکمه‌ی قدیمی یا منقضی‌شده می‌زند."""
    if not isinstance(exc, TelegramBadRequest):
        return False
    text = str(exc).lower()
    return "query is too old" in text or "query id is invalid" in text


async def answer_cb(cb: CallbackQuery, text: str | None = None, show_alert: bool = False) -> bool:
    """پاسخ به دکمه‌ی شیشه‌ای؛ اگر دکمه منقضی شده باشد خطا نمی‌دهد و فقط ثبت می‌کند."""
    try:
        await cb.answer(text, show_alert=show_alert)
        return True
    except TelegramBadRequest as exc:
        if is_stale_callback_error(exc):
            user_id = cb.from_user.id if cb.from_user else "?"
            log.info("کلیک روی دکمه‌ی قدیمی ربات نادیده گرفته شد | user=%s | %s", user_id, exc)
            return False
        raise


async def show(target: Message | CallbackQuery, text: str, markup: InlineKeyboardMarkup | None = None,
               toast: str | None = None) -> None:
    """برای callback پیام فعلی را ویرایش می‌کند، وگرنه پیام جدید می‌فرستد."""
    if isinstance(target, CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as exc:
            if "not modified" not in str(exc):
                # مثلاً پیام عکس‌دار: پیام جدید بفرست
                await target.message.answer(text, reply_markup=markup)
        await answer_cb(target, toast)  # toast: پیام کوتاه بالای صفحه (بدون پیام جدید در گفتگو)
    else:
        await target.answer(text, reply_markup=markup)


async def current_coach(session: AsyncSession, auth: AuthContext) -> Coach | None:
    return (await session.execute(select(Coach).where(Coach.user_id == auth.user_id))).scalar_one_or_none()


async def current_athlete(session: AsyncSession, auth: AuthContext) -> Athlete | None:
    return (await session.execute(select(Athlete).where(Athlete.user_id == auth.user_id))).scalar_one_or_none()


def arg(cb: CallbackQuery, index: int, default: int = 0) -> int:
    try:
        return int(cb.data.split(":")[index])
    except (IndexError, ValueError, AttributeError):
        return default


async def bot_username(bot) -> str:
    return (await bot.me()).username or ""


def reusable(router):
    """روتر سطح ماژول را قابل الصاق به Dispatcher جدید می‌کند (مثلاً در تست‌ها؛ در اجرای واقعی فقط یک‌بار الصاق می‌شود)."""
    router._parent_router = None
    return router
