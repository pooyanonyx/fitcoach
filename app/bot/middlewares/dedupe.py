"""جلوگیری از اجرای دوباره‌ی دکمه‌هایی که هر اجرا اثر مالی یا داده‌ای دارد (دوبار زدن سریع)."""
from __future__ import annotations

import time

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery

# پیشوند callback -> پنجره‌ی ثانیه‌ای. «انجام جلسه» دو بار در یک دقیقه معنا ندارد.
WINDOWS = {
    "au:go:": 5.0,                                       # روز/اعتبار/نوع اشتراک
    "adm:cg:": 5.0, "adm:cr:": 5.0, "adm:sy:": 5.0,      # تمدید، اعتبار و کاهش از کارت مربی
    "adm:ct:": 5.0, "af:dt:": 3.0, "af:pt:": 3.0,        # روشن/خاموش کردن
    "af:rr:": 5.0, "af:ry:": 5.0,
    "at:done:": 60.0,
}


class DuplicateTapMiddleware(BaseMiddleware):
    def __init__(self) -> None:
        self.seen: dict[tuple, float] = {}

    async def __call__(self, handler, event, data):
        window = None
        if isinstance(event, CallbackQuery) and event.data and event.message is not None:
            window = next((w for p, w in WINDOWS.items() if event.data.startswith(p)), None)
        if window is None:
            return await handler(event, data)
        key = (event.from_user.id, event.message.message_id, event.data)
        now = time.monotonic()
        if len(self.seen) > 1000:
            self.seen = {k: v for k, v in self.seen.items() if v > now}
        if self.seen.get(key, 0) > now:
            await event.answer("این درخواست همین حالا دریافت شد.")
            return None
        self.seen[key] = now + window
        try:
            return await handler(event, data)
        except BaseException:
            self.seen.pop(key, None)   # خطا = چیزی ثبت نشد؛ تلاش دوباره مجاز است
            raise
