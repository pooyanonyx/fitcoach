from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, Plan, Program, Subscription
from app.security.audit import record_audit
from app.services import credit_service
from app.utils.dates import as_utc, utcnow

PLAN_DAYS = {Plan.MONTHLY: 30, Plan.YEARLY: 365}
PLAN_LABEL = {Plan.MONTHLY: "ماهانه", Plan.YEARLY: "سالانه", Plan.TRIAL: "آزمایشی",
              Plan.MANUAL: "اعطای ادمین", Plan.CREDITS: "بسته اعتبار"}


class SubscriptionRequired(Exception):
    pass


async def active_until(session: AsyncSession, coach_id: int):
    """پایان آخرین بازه‌ی اشتراک (None اگر هرگز نداشته). ممکن است در گذشته باشد."""
    return as_utc((await session.execute(
        select(func.max(Subscription.ends_at)).where(Subscription.coach_id == coach_id)
    )).scalar_one())


async def active_until_for(session: AsyncSession, coach_ids: list[int]) -> dict[int, datetime | None]:
    """Bulk version of active_until for coach lists (one query)."""
    if not coach_ids:
        return {}
    rows = await session.execute(
        select(Subscription.coach_id, func.max(Subscription.ends_at))
        .where(Subscription.coach_id.in_(coach_ids)).group_by(Subscription.coach_id)
    )
    return {cid: as_utc(end) for cid, end in rows.all()}


async def is_active(session: AsyncSession, coach_id: int) -> bool:
    end = await active_until(session, coach_id)
    return end is not None and end > utcnow()


async def require_active(session: AsyncSession, coach_id: int) -> None:
    if not await is_active(session, coach_id):
        raise SubscriptionRequired()


async def grant_days(session: AsyncSession, coach_id: int, days: int, plan: Plan,
                     invoice_id: int | None = None) -> Subscription:
    """تمدید از max(اکنون، پایان فعلی) تا روزهای باقی‌مانده از دست نروند."""
    if plan != Plan.TRIAL:   # purchases AND admin grants
        await convert_demo(session, coach_id, plan=plan.value, invoice_id=invoice_id)
    now = utcnow()
    end = await active_until(session, coach_id)
    start = end if end and end > now else now
    was_expired = end is None or end <= now
    sub = Subscription(coach_id=coach_id, plan=plan, invoice_id=invoice_id,
                       starts_at=start, ends_at=start + timedelta(days=days))
    session.add(sub)
    await session.flush()
    if was_expired and plan != Plan.TRIAL:
        # تمدید پس از پایان اشتراک: برنامه‌ها و لینک‌های موجود دوباره فعال می‌شوند.
        await session.execute(update(Program).where(Program.coach_id == coach_id)
                              .values(share_active_at=now))
    if plan in (Plan.MONTHLY, Plan.YEARLY):   # تمدید: به مانده‌ی قبلی اضافه می‌شود
        await credit_service.add(session, coach_id, credit_service.PER_SUBSCRIPTION, "sub", f"sub:{sub.id}")
    return sub


async def convert_demo(session: AsyncSession, coach_id: int, **details) -> None:
    """Make a demo account permanent, so the demo cleanup can never delete it. Safe to call repeatedly."""
    coach = await session.get(Coach, coach_id)
    if coach is None or coach.demo_expires_at is None or coach.demo_converted_at is not None:
        return
    coach.demo_converted_at = utcnow()
    coach.demo_expires_at = None
    await record_audit(session, action="demo.converted", target_type="coach", target_id=coach_id,
                       details=details or None)
    await session.flush()


async def set_plan_type(session: AsyncSession, coach_id: int, plan: Plan) -> int:
    """تغییر نوع اشتراک(های) فعال مربی؛ پایان زمانی تغییر نمی‌کند."""
    now = utcnow()
    rows = (await session.execute(
        select(Subscription).where(Subscription.coach_id == coach_id)
        .order_by(Subscription.id.desc()))).scalars().all()
    active = [r for r in rows if as_utc(r.ends_at) > now]
    for r in active:
        r.plan = plan
    await session.flush()
    return len(active)


async def reduce_time(session: AsyncSession, coach_id: int, days: int | None) -> datetime | None:
    """کم‌کردن از زمان باقی‌مانده (None = صفر کردن). ردیف‌ها حذف نمی‌شوند و حساب دست نمی‌خورد.

    خروجی: پایان تازه، یا None اگر اشتراک فعالی نبود.
    """
    now = utcnow()
    end = await active_until(session, coach_id)
    if end is None or end <= now:
        return None
    new_end = now if days is None else max(now, end - timedelta(days=days))
    rows = (await session.execute(
        select(Subscription).where(Subscription.coach_id == coach_id).order_by(Subscription.id))).scalars().all()
    cut = [r for r in rows if as_utc(r.ends_at) > new_end]
    for r in cut:
        r.ends_at, r.starts_at = new_end, min(as_utc(r.starts_at), new_end)
        r.reminded_3d = r.reminded_1d = r.expired_notified = True   # جلوگیری از یادآوری تکراری
    if new_end > now:   # فقط یک ردیف یادآوری‌های تازه را بفرستد
        cut[-1].reminded_3d = cut[-1].reminded_1d = cut[-1].expired_notified = False
    await session.flush()
    return new_end
