from __future__ import annotations

from aiogram import BaseMiddleware
from aiogram.types import Message

from app.bot.keyboards.menus import BACK, MENUS, VISITOR_MENU
from app.handlers.helpers import OPEN_APP_TEXT

ALL_MENU_TEXTS = frozenset(t for items in (*MENUS.values(), VISITOR_MENU, [BACK], [OPEN_APP_TEXT]) for t in items)


class MenuResetMiddleware(BaseMiddleware):
    """اگر کاربر وسط یک گفتگو (FSM) دکمه‌ی منو یا دستور بفرستد، گفتگوی نیمه‌کاره لغو می‌شود
    تا متن دکمه به‌اشتباه به‌عنوان ورودی (نام، عنوان و ...) ذخیره نشود."""

    async def __call__(self, handler, event, data):
        if isinstance(event, Message) and event.text and data.get("raw_state"):
            if event.text in ALL_MENU_TEXTS or event.text.startswith("/"):
                await data["state"].clear()
                data["raw_state"] = None
        return await handler(event, data)
