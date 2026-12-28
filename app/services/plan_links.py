"""لینک برنامه: همیشه نسخه‌ی فعلی را نشان می‌دهد.

عمر برنامه به پایان اشتراک مربی گره خورده است: تا وقتی اشتراک فعال است لینک باز است،
مگر این‌که ۱۰ روز هیچ بازدید انسانی نداشته باشد. با پایان اشتراک لینک فوراً غیرفعال
می‌شود و مربی ۷ روز برای تمدید فرصت دارد؛ با تمدید همان لینک دوباره فعال می‌شود.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, update

from app.database.models import PlanLinkVisit, Program, WorkoutLog
from app.services import nutrition_service, program_service as ps
from app.utils.dates import as_utc, utcnow

IDLE = timedelta(days=10)       # بی‌استفاده بودن مجاز در دوره‌ی اشتراک فعال
GRACE = timedelta(days=7)       # مهلت تمدید پس از پایان اشتراک
base_url = ""   # وقتی وب‌سرور روشن شد پر می‌شود
RULES = ("لینک همیشه آخرین نسخه‌ی برنامه را نشان می‌دهد و تا پایان اشتراک مربی فعال است. "
         "با پایان اشتراک، لینک فوراً غیرفعال می‌شود و مربی ۷ روز برای تمدید فرصت دارد؛ "
         "با تمدید، همان لینک دوباره فعال می‌شود.")


def last_activity(p: Program) -> datetime:
    """آخرین بازدید انسانی ثبت‌شده (یا زمان ساخت اگر هنوز بازدیدی ثبت نشده)."""
    return as_utc(p.share_active_at or p.created_at)


def idle_deadline(p: Program) -> datetime:
    return last_activity(p) + IDLE


def grace_end(sub_ends_at: datetime) -> datetime:
    return as_utc(sub_ends_at) + GRACE


def expires_at(p: Program, sub_ends_at: datetime | None) -> datetime | None:
    """تاریخ انقضای نمایشی لینک برای مربی و ورزشکار: پایان اعتبار اشتراک مربی.

    پاک‌سازی داخلیِ ۱۰ روز بی‌استفاده‌گی و مهلت ۷ روزه‌ی تمدید جزئیات سرورند و
    در تاریخ انقضای لینک نمایش داده نمی‌شوند.
    """
    if not p.share_token:
        return None
    if sub_ends_at is None:
        return None
    return as_utc(sub_ends_at)


def alive(p: Program, sub_ends_at: datetime | None, now: datetime | None = None) -> bool:
    """لینک عمومی همین حالا در دسترس است؟ فقط اشتراک فعال و بی‌استفاده‌گی کمتر از ۱۰ روز."""
    if not p.share_token or sub_ends_at is None:
        return False
    now = now or utcnow()
    return as_utc(sub_ends_at) > now and now < idle_deadline(p)


def retention_until(p: Program, sub_ends_at: datetime | None,
                    now: datetime | None = None) -> datetime:
    """زمان حذف برنامه: یا ۱۰ روز بی‌استفاده‌گی، یا پایان مهلت ۷ روزه‌ی پس از اشتراک."""
    now = now or utcnow()
    if sub_ends_at is None:
        return idle_deadline(p)
    end = as_utc(sub_ends_at)
    if now < end:
        idle = idle_deadline(p)
        return idle if idle < end else end + GRACE
    return end + GRACE


def touch(p: Program, now: datetime | None = None) -> None:
    """فعالیت واقعی مربی یا ورزشکار (ربات‌ها شمرده نمی‌شوند). برنامه‌ی منقضی را زنده نمی‌کند.

    فعالیت مربی روی برنامه‌ی بدون لینک هم ثبت می‌شود تا پاک‌سازیِ بی‌استفاده‌گی آن را حذف نکند.
    """
    if p.confirmed_at is None:
        return
    now = now or utcnow()
    if now >= idle_deadline(p):
        return   # بی‌استفاده‌گی ۱۰ روزه با هیچ فعالیتی جبران نمی‌شود
    p.share_active_at = now


def url_for(p: Program) -> str | None:
    """آدرس کامل لینک موجود؛ اگر توکن یا آدرس عمومی وب‌سرور آماده نیست None."""
    if not p.share_token or not base_url:
        return None
    return f"{base_url}/p/{p.share_token}"


def current_url(p: Program, sub_ends_at: datetime | None,
                now: datetime | None = None) -> str | None:
    """لینک عمومیِ معتبرِ موجود (بدون ساخت یا تغییر داده)؛ در غیر این صورت None."""
    if not alive(p, sub_ends_at, now):
        return None
    return url_for(p)


def create(p: Program, sub_ends_at: datetime | None) -> str:
    if ps.is_building(p):
        raise ps.ProgramError("ابتدا برنامه را تأیید و ذخیره کنید.")
    now = utcnow()
    if sub_ends_at is None or as_utc(sub_ends_at) <= now:
        raise ps.ProgramError("برای اشتراک‌گذاری، اشتراک را تمدید کنید.")
    if now >= idle_deadline(p):
        raise ps.ProgramError("بیش از ۱۰ روز از آخرین بازدید این برنامه گذشته است.")
    if not base_url:
        raise ps.ProgramError("وب‌سرور روشن نیست (PUBLIC_BASE_URL).")
    if not p.share_token:   # لینک قبلی حفظ و در صورت تمدید دوباره فعال می‌شود
        p.share_token = secrets.token_urlsafe(24)
    p.share_active_at = now
    return url_for(p)


def ensure(p: Program, sub_ends_at: datetime | None) -> str:
    """لینک معتبر موجود را دوباره استفاده و بازدید را تازه کن؛ فقط در صورت نبود آن بساز."""
    existing = current_url(p, sub_ends_at)
    if existing:
        touch(p)
        return existing
    return create(p, sub_ends_at)


async def delete_plan(session, p: Program) -> None:
    """حذف فوری برنامه با وابسته‌هایش؛ لینک همان لحظه باطل، کتابخانه و سوابق مالی دست نمی‌خورند."""
    p.share_token = None
    await session.flush()
    # If a regular plan is removed, cycle weeks that reuse it become empty; cycle-owned copies are hidden assets.
    from app.database.models import CycleWeek
    await session.execute(update(CycleWeek).where(CycleWeek.program_id == p.id).values(program_id=None))
    await session.execute(update(CycleWeek).where(CycleWeek.nutrition_program_id == p.id)
                          .values(nutrition_program_id=None))
    await session.execute(delete(PlanLinkVisit).where(PlanLinkVisit.program_id == p.id))
    await session.execute(delete(WorkoutLog).where(WorkoutLog.program_id == p.id))
    if await nutrition_service.current(session, p.id) is not None:
        p.nutrition = None   # delete-orphan cascade removes the plan, meals and items
        await session.flush()
    p.items.clear()   # delete-orphan
    await session.flush()
    await session.refresh(p, ["days"])
    await ps._drop_days(session, list(p.days))
    await session.delete(p)
    await session.flush()
