from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Plan, Subscription
from app.utils.dates import as_utc, utcnow

PLAN_DAYS = {Plan.MONTHLY: 30, Plan.YEARLY: 365}
PLAN_LABEL = {Plan.MONTHLY: "ماهانه", Plan.YEARLY: "سالانه", Plan.TRIAL: "آزمایشی", Plan.MANUAL: "اعطای ادمین"}


class SubscriptionRequired(Exception):
    pass


async def active_until(session: AsyncSession, coach_id: int):
    """پایان آخرین بازه‌ی اشتراک (None اگر هرگز نداشته). ممکن است در گذشته باشد."""
    return as_utc((await session.execute(
        select(func.max(Subscription.ends_at)).where(Subscription.coach_id == coach_id)
    )).scalar_one())


async def is_active(session: AsyncSession, coach_id: int) -> bool:
    end = await active_until(session, coach_id)
    return end is not None and end > utcnow()


async def require_active(session: AsyncSession, coach_id: int) -> None:
    if not await is_active(session, coach_id):
        raise SubscriptionRequired()


async def grant_days(session: AsyncSession, coach_id: int, days: int, plan: Plan,
                     invoice_id: int | None = None) -> Subscription:
    """تمدید از max(اکنون، پایان فعلی) تا روزهای باقی‌مانده از دست نروند."""
    now = utcnow()
    end = await active_until(session, coach_id)
    start = end if end and end > now else now
    sub = Subscription(coach_id=coach_id, plan=plan, invoice_id=invoice_id,
                       starts_at=start, ends_at=start + timedelta(days=days))
    session.add(sub)
    await session.flush()
    return sub
