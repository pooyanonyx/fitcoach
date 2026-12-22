"""اعتبار ساخت برنامه: دفتر کل فقط‌افزودنی؛ مانده = جمع ردیف‌ها (انتقال به دوره‌ی بعد خودکار است).

منابع: sub (اشتراک ماهانه/سالانه)، pkg (بسته‌ی خریداری‌شده)، admin (تنظیم ادمین)، plan (مصرف ساخت/ویرایش/واگذاری).
"""
from __future__ import annotations

from sqlalchemy import func, insert, literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, CreditEntry
from app.utils.dates import utcnow

PER_SUBSCRIPTION = 15
RULES = (
    "هر اشتراک ماهانه یا سالانه ۱۵ اعتبار دارد و مانده‌ی قبلی با تمدید حفظ می‌شود. "
    "ساخت و ذخیره‌ی برنامه‌ی تازه ۱ اعتبار مصرف می‌کند. ویرایش هر برنامه‌ی ذخیره‌شده "
    "(نام، توضیحات، جلسه‌ها، حرکات، وزن و قد یا واگذاری به ورزشکار دیگر) هم ۱ اعتبار می‌خواهد و "
    "پیش از شروع ویرایش تأیید گرفته می‌شود. کپی‌کردن برنامه برای ورزشکار دیگر ۱ اعتبار جدید می‌خواهد. "
    "اگر ویرایش لغو یا ناموفق باشد اعتباری مصرف نمی‌شود. حذف یا انقضای برنامه اعتبار را برنمی‌گرداند."
)


async def _converted(session: AsyncSession, coach_id: int) -> bool:
    coach = await session.get(Coach, coach_id)
    return bool(coach is not None and coach.demo_converted_at is not None)


async def balance(session: AsyncSession, coach_id: int) -> int:
    q = select(func.coalesce(func.sum(CreditEntry.amount), 0)).where(CreditEntry.coach_id == coach_id)
    if await _converted(session, coach_id):
        q = q.where(CreditEntry.source != "demo")
    return int((await session.execute(q)).scalar_one())


async def breakdown(session: AsyncSession, coach_id: int) -> dict[str, int]:
    q = (select(CreditEntry.source, func.sum(CreditEntry.amount))
         .where(CreditEntry.coach_id == coach_id).group_by(CreditEntry.source))
    if await _converted(session, coach_id):
        q = q.where(CreditEntry.source != "demo")
    rows = dict((await session.execute(q)).all())
    sub = int(rows.get("sub", 0))
    pkg = int(rows.get("pkg", 0))
    admin = int(rows.get("admin", 0))
    demo = int(rows.get("demo", 0))
    used = int(-rows.get("plan", 0))
    return {"included": sub, "purchased": pkg, "admin": admin, "demo": demo, "used": used,
            "remaining": sub + pkg + admin + demo - used}


async def history(session: AsyncSession, coach_id: int, limit: int = 50) -> list[CreditEntry]:
    return list((await session.execute(
        select(CreditEntry).where(CreditEntry.coach_id == coach_id)
        .order_by(CreditEntry.id.desc()).limit(limit)
    )).scalars().all())


async def summary(session: AsyncSession, coach_id: int) -> str:
    b = await breakdown(session, coach_id)
    return (f"اعتبار ساخت برنامه: {b['remaining']} (از اشتراک: {b['included']}، "
            f"بسته‌ی خریداری‌شده: {b['purchased']}، آزمایشی: {b['demo']}، تنظیم ادمین: {b['admin']}، مصرف‌شده: {b['used']})")


async def add(session: AsyncSession, coach_id: int, amount: int, source: str, ref: str | None = None,
              actor: int | None = None) -> CreditEntry:
    entry = CreditEntry(coach_id=coach_id, amount=amount, source=source, ref=ref, actor_user_id=actor)
    session.add(entry)
    await session.flush()
    return entry


async def consume(session: AsyncSession, coach_id: int, ref: str) -> bool:
    """مصرف ۱ اعتبار با ref یکتا (idempotent): اگر قبلاً با همین ref مصرف شده باشد True برمی‌گردد."""
    existing = (await session.execute(select(CreditEntry.id).where(CreditEntry.ref == ref))).first()
    if existing is not None:
        return True   # این عملیات قبلاً ثبت شده؛ مصرف دوباره انجام نمی‌شود
    await session.execute(select(Coach.id).where(Coach.id == coach_id).with_for_update())
    have = select(func.coalesce(func.sum(CreditEntry.amount), 0)).where(CreditEntry.coach_id == coach_id)
    try:
        async with session.begin_nested():
            result = await session.execute(insert(CreditEntry).from_select(
                ["coach_id", "amount", "source", "ref", "created_at"],
                select(literal(coach_id), literal(-1), literal("plan"), literal(ref),
                       literal(utcnow(), CreditEntry.created_at.type)).where(have.scalar_subquery() >= 1)))
            return result.rowcount == 1
    except IntegrityError:
        return True   # درخواست هم‌زمان با همان ref؛ آن یکی ثبت کرده است
