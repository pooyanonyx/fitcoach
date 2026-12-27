from __future__ import annotations

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, ReplyKeyboardRemove

from app.security.authorization import INACTIVE, AuthContext, resolve_role
from app.services.user_service import get_or_create_user


class AuthMiddleware(BaseMiddleware):
    """هویت را فقط از context رسمی تلگرام (event_from_user) می‌گیرد و نقش را تعیین می‌کند."""

    def __init__(self, admin_ids: frozenset[int]) -> None:
        self.admin_ids = admin_ids

    async def __call__(self, handler, event, data):
        tg_user = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return None

        # فقط گفتگوی خصوصی؛ پیام‌های گروه/کانال نادیده گرفته می‌شوند.
        chat = None
        if isinstance(event, Message):
            chat = event.chat
        elif isinstance(event, CallbackQuery) and event.message is not None:
            chat = event.message.chat
        if chat is not None and chat.type != "private":
            return None

        user = await get_or_create_user(
            data["session"],
            telegram_id=tg_user.id,
            full_name=tg_user.full_name,
            username=tg_user.username,
            admin_ids=self.admin_ids,
        )
        role = resolve_role(tg_user.id, user.role, self.admin_ids, user.is_active)
        data["current_user"] = user
        data["auth"] = AuthContext(
            telegram_id=tg_user.id, user_id=user.id, role=role, is_active=user.is_active
        )
        data["role"] = role
        # دسترسی غیرفعال = هیچ بخشی از ربات (ادمین‌ها هرگز مسدود نمی‌شوند). داده‌ها دست نمی‌خورند.
        # تنها استثنا: لینک عمومی GIF که برای هر کسی باز است.
        public = isinstance(event, Message) and (event.text or "").startswith("/start g_")
        if not user.is_active and tg_user.id not in self.admin_ids and not public:
            if isinstance(event, CallbackQuery):
                await event.answer(INACTIVE, show_alert=True)
            elif isinstance(event, Message):
                await event.answer(INACTIVE, reply_markup=ReplyKeyboardRemove())
            return None
        return await handler(event, data)
