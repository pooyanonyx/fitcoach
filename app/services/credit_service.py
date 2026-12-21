"""اعتبار ساخت برنامه: دفتر کل فقط‌افزودنی؛ مانده = جمع ردیف‌ها (انتقال به دوره‌ی بعد خودکار است)."""
from __future__ import annotations

from sqlalchemy import func, insert, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import CreditEntry
from app.utils.dates import utcnow

PER_SUBSCRIPTION = 15
RULES = ("هر اشتراک ماهانه یا سالانه ۱۵ اعتبار دارد و مانده‌ی قبلی حفظ می‌شود. هر «تأیید و ذخیره»ی برنامه‌ی تازه "
         "۱ اعتبار مصرف می‌کند. ویرایش رایگان است. ورزشکارِ برنامه عوض نمی‌شود. حذف یا انقضا اعتبار را برنمی‌گرداند.")


async def balance(session: AsyncSession, coach_id: int) -> int:
    return (await session.execute(select(func.coalesce(func.sum(CreditEntry.amount), 0))
                                  .where(CreditEntry.coach_id == coach_id))).scalar_one()


async def summary(session: AsyncSession, coach_id: int) -> str:
    rows = dict((await session.execute(select(CreditEntry.source, func.sum(CreditEntry.amount))
                                       .where(CreditEntry.coach_id == coach_id).group_by(CreditEntry.source))).all())
    return (f"اعتبار ساخت برنامه: {sum(rows.values())} (از اشتراک: {rows.get('sub', 0)}، "
            f"تنظیم ادمین: {rows.get('admin', 0)}، ساخته‌شده: {-rows.get('plan', 0)})")


async def add(session: AsyncSession, coach_id: int, amount: int, source: str, ref: str | None = None,
              actor: int | None = None) -> None:
    session.add(CreditEntry(coach_id=coach_id, amount=amount, source=source, ref=ref, actor_user_id=actor))
    await session.flush()


async def consume(session: AsyncSession, coach_id: int, ref: str) -> bool:
    """یک دستور شرطی: بدون مانده چیزی ثبت نمی‌شود؛ ref یکتا از مصرف دوباره جلوگیری می‌کند."""
    have = select(func.coalesce(func.sum(CreditEntry.amount), 0)).where(CreditEntry.coach_id == coach_id)
    result = await session.execute(insert(CreditEntry).from_select(
        ["coach_id", "amount", "source", "ref", "created_at"],
        select(literal(coach_id), literal(-1), literal("plan"), literal(ref),
               literal(utcnow(), CreditEntry.created_at.type)).where(have.scalar_subquery() >= 1)))
    return result.rowcount == 1
