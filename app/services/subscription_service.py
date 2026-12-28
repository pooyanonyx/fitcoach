from __future__ import annotations

import math
from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.locks import lock_coaches
from app.database.models import Coach, Invoice, Plan, Program, Subscription, TrainingCycle
from app.security.audit import record_audit
from app.services import credit_service
from app.utils.dates import as_utc, fmt_date, utcnow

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


def days_left(until: datetime | None, now: datetime | None = None) -> int:
    """Whole days remaining, counting a partial day as a full day (consistent everywhere).

    A freshly granted 30-day subscription shows 30 days, not 29; a trial shows 3, not 2.
    Returns 0 for a missing or elapsed end time.
    """
    if until is None:
        return 0
    current = as_utc(now) if now is not None else utcnow()
    seconds = (as_utc(until) - current).total_seconds()
    if seconds <= 0:
        return 0
    return max(1, math.ceil(seconds / 86400))


def _build_snapshot(coach: Coach, end: datetime | None, plan: str | None, now: datetime) -> dict:
    end = as_utc(end) if end is not None else None
    active = bool(end is not None and end > now)
    demo_ends = coach.demo_expires_at
    demo_active = bool(demo_ends is not None and coach.demo_converted_at is None and as_utc(demo_ends) > now)
    return {
        "end": end,
        "active": active,
        "days_left": days_left(end, now) if active else 0,
        "plan": plan,
        "demo_active": demo_active,
        "demo_ends_at": demo_ends,
        "demo_days_left": days_left(demo_ends, now) if demo_active else 0,
    }


async def status_snapshot(session: AsyncSession, coach: Coach, *, now: datetime | None = None) -> dict:
    """Single source of truth for subscription/demo state shown in the bot and Mini App."""
    now = as_utc(now) if now is not None else utcnow()
    end = await active_until(session, coach.id)
    plan = None
    if end is not None:
        plan_row = (await session.execute(
            select(Subscription.plan).where(Subscription.coach_id == coach.id)
            .order_by(Subscription.ends_at.desc(), Subscription.id.desc()).limit(1)
        )).scalars().first()
        plan = plan_row.value if plan_row is not None else None
    return _build_snapshot(coach, end, plan, now)


async def status_map(session: AsyncSession, coaches: list[Coach], *, now: datetime | None = None) -> dict[int, dict]:
    """Bulk version of status_snapshot for coach lists (constant number of queries)."""
    now = as_utc(now) if now is not None else utcnow()
    ids = [c.id for c in coaches]
    ends = await active_until_for(session, ids)
    plans: dict[int, str] = {}
    if ids:
        rows = (await session.execute(
            select(Subscription.coach_id, Subscription.plan)
            .where(Subscription.coach_id.in_(ids))
            .order_by(Subscription.coach_id, Subscription.ends_at.desc(), Subscription.id.desc())
        )).all()
        for cid, plan in rows:
            plans.setdefault(cid, plan.value if hasattr(plan, "value") else plan)
    return {c.id: _build_snapshot(c, ends.get(c.id), plans.get(c.id), now) for c in coaches}


def status_line(snap: dict, *, html: bool = False, none: str = "اشتراک فعال ندارید.") -> str:
    """Canonical subscription status text shared by bot menus and the Mini App."""
    if snap["active"]:
        date = fmt_date(snap["end"])
        if html:
            date = f"<b>{date}</b>"
        return f"✅ اشتراک فعال تا {date} ({snap['days_left']} روز مانده)"
    if snap["end"]:
        return f"⛔ اشتراک منقضی از {fmt_date(snap['end'])}"
    return none


def demo_line(snap: dict, *, html: bool = False) -> str:
    """Canonical active-demo line (empty when the demo is not active)."""
    if not snap["demo_active"]:
        return ""
    date = fmt_date(snap["demo_ends_at"], True)
    if html:
        date = f"<b>{date}</b>"
    return f"🎁 دوره‌ی آزمایشی ۳ روزه فعال است — تا {date} ({snap['demo_days_left']} روز مانده)"


async def is_active(session: AsyncSession, coach_id: int) -> bool:
    end = await active_until(session, coach_id)
    return end is not None and end > utcnow()


async def require_active(session: AsyncSession, coach_id: int) -> None:
    if not await is_active(session, coach_id):
        raise SubscriptionRequired()


async def grant_days(session: AsyncSession, coach_id: int, days: int, plan: Plan,
                     invoice_id: int | None = None, credits: int | None = None) -> Subscription:
    """تمدید از max(اکنون، پایان فعلی) تا روزهای باقی‌مانده از دست نروند."""
    await lock_coaches(session, coach_id)   # two grants at once must add up, not overlap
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
        await session.execute(update(TrainingCycle).where(TrainingCycle.coach_id == coach_id)
                              .values(share_active_at=now))
    if plan in (Plan.MONTHLY, Plan.YEARLY):   # تمدید: به مانده‌ی قبلی اضافه می‌شود
        amount = credits
        if amount is None:
            if invoice_id is not None:
                inv = await session.get(Invoice, invoice_id)
                amount = int(getattr(inv, "credits", 0) or 0) if inv is not None else 0
                if amount <= 0 and inv is not None and getattr(inv, "product", None) is not None:
                    amount = int(inv.product.credits or 0)
                if amount <= 0 and inv is not None and getattr(inv, "product", None) is None:
                    amount = credit_service.PER_SUBSCRIPTION
            else:
                amount = credit_service.PER_SUBSCRIPTION
        if amount and amount > 0:
            await credit_service.add(session, coach_id, int(amount), "sub", f"sub:{sub.id}")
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
    await lock_coaches(session, coach_id)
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
