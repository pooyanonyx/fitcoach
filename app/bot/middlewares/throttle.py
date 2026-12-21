from __future__ import annotations

import time
from collections import defaultdict, deque

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery


class ThrottleMiddleware(BaseMiddleware):
    """محدودکننده‌ی ساده‌ی نرخ در حافظه: حداکثر `limit` رویداد در هر `window` ثانیه برای هر کاربر."""

    def __init__(self, limit: int = 12, window: float = 10.0) -> None:
        self.limit, self.window = limit, window
        self.hits: dict[int, deque[float]] = defaultdict(deque)
        self.warned: dict[int, float] = {}

    async def __call__(self, handler, event, data):
        user = data.get("event_from_user")
        if user is None:
            return await handler(event, data)
        now, q = time.monotonic(), self.hits[user.id]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            if isinstance(event, CallbackQuery):
                await event.answer("لطفاً کمی آرام‌تر.")
            elif now - self.warned.get(user.id, 0) > self.window:
                self.warned[user.id] = now
                await event.answer("⏳ درخواست‌های شما زیاد است؛ چند ثانیه صبر کنید.")
            return None
        q.append(now)
        if len(self.hits) > 5000:  # جلوگیری از رشد حافظه
            self.hits = defaultdict(deque, {k: v for k, v in self.hits.items() if v and now - v[-1] <= self.window})
        return await handler(event, data)
