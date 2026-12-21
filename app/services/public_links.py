"""لینک عمومی و فقط‌خواندنیِ GIF یک حرکت (وب، یا بدون وب‌سرور: دیپ‌لینک تلگرام).

توکن تصادفی است (۱۲۸ بیت) و هیچ ربطی به شناسه‌ی دیتابیس ندارد. تا وقتی وب‌سرور با موفقیت
راه نیفتاده باشد ``base_url`` خالی می‌ماند و لینک ``t.me/<bot>?start=g_<token>`` ساخته می‌شود.
"""
from __future__ import annotations

import secrets

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Exercise

base_url = ""   # فقط app.public_web.start مقدارش را پر می‌کند


def enabled() -> bool:
    return bool(base_url)


def shareable(ex: Exercise | None) -> bool:
    """فقط حرکت مرکزی، فعال و دارای GIF."""
    return bool(ex and ex.coach_id is None and not ex.is_archived and ex.has_gif)


async def link_for(session: AsyncSession, ex: Exercise, bot_username: str = "") -> str:
    """لینک وب (بدون تلگرام)؛ اگر وب‌سرور خاموش است، لینک تلگرامیِ عمومی با همان توکن تصادفی."""
    if not ex.public_token:
        # UPDATE شرطی: دو درخواست هم‌زمان هرگز لینکِ همدیگر را باطل نمی‌کنند
        await session.execute(update(Exercise).where(Exercise.id == ex.id, Exercise.public_token.is_(None))
                              .values(public_token=secrets.token_urlsafe(16))
                              .execution_options(synchronize_session=False))
        await session.commit()   # پیش از ارسال لینک باید ذخیره شده باشد
        await session.refresh(ex, ["public_token"])
    if base_url:
        return f"{base_url}/g/{ex.public_token}"
    return f"https://t.me/{bot_username}?start=g_{ex.public_token}"


async def find(session: AsyncSession, token: str) -> Exercise | None:
    ex = (await session.execute(select(Exercise).where(Exercise.public_token == token))).scalar_one_or_none()
    return ex if shareable(ex) else None
