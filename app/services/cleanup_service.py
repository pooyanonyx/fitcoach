"""پاک‌سازی: برنامه‌های منقضی و فایل‌های یتیم. بدون تایمر در حافظه؛ هر اجرا فقط از دیتابیس/دیسک تصمیم می‌گیرد،
بارها اجرا شدنش بی‌خطر است و اجرای جاافتاده در اجرای بعدی جبران می‌شود."""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Exercise, Invoice, Program
from app.services import plan_links
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, utcnow

log = logging.getLogger(__name__)
ORPHAN_AGE = timedelta(hours=24)   # فایل تازه ممکن است هنوز در حال آپلود/ثبت باشد
NOTICE = "برنامه‌ها موقتی‌اند: حداکثر ۳۰ روز پس از ساخت، یا ۷ روز بدون بازدید مربی یا ورزشکار؛ سپس برای همیشه حذف می‌شوند و اعتبار برنمی‌گردد."
FOLDERS = ("receipts", "exports", "exercises/gifs", "exercises/videos", "exercises/images")


def expired(p: Program, now=None) -> bool:
    """فقط برنامه‌های «موقت» (ساخته‌شده پس از مهاجرت): ۳۰ روز از ساخت، یا ۷ روز بدون فعالیت."""
    now = now or utcnow()
    last = as_utc(p.share_active_at or p.created_at)
    return p.temp and (now >= as_utc(p.created_at) + plan_links.MAX_AGE or now >= last + plan_links.IDLE)


async def purge_plans(session: AsyncSession, now=None) -> int:
    n = 0
    for p in (await session.execute(select(Program).where(Program.temp.is_(True)))).scalars().all():
        if expired(p, now):
            await plan_links.delete_plan(session, p)   # لینک و برنامه با هم؛ اعتبار برنمی‌گردد
            n += 1
    return n


async def purge_orphans(session: AsyncSession, storage: LocalStorage, now=None) -> int:
    """فایلِ بدون ارجاع در دیتابیس و قدیمی‌تر از ۲۴ ساعت. فایل‌های ارجاع‌شده (کتابخانه، رسید) هرگز حذف نمی‌شوند."""
    now = now or utcnow()
    used: set[str] = set()
    for col in (Invoice.receipt_path, Exercise.gif_path, Exercise.video_path, Exercise.image_path):
        used |= {r for (r,) in (await session.execute(select(col).where(col.is_not(None)))).all()}
    n = 0
    for folder in FOLDERS:
        base = storage.root / folder
        for f in base.glob("*") if base.is_dir() else []:
            rel = f"{folder}/{f.name}"
            if f.is_file() and rel not in used and now.timestamp() - f.stat().st_mtime > ORPHAN_AGE.total_seconds():
                storage.delete(rel)
                n += 1
    return n
