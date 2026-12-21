"""لینک برنامه: همیشه نسخه‌ی فعلی را نشان می‌دهد. حداکثر ۳۰ روز از ساخت برنامه و تا ۷ روز بی‌استفاده."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete

from app.database.models import Program, WorkoutLog
from app.services import program_service as ps
from app.utils.dates import as_utc, utcnow

MAX_AGE, IDLE = timedelta(days=30), timedelta(days=7)
base_url = ""   # وقتی وب‌سرور روشن شد پر می‌شود
RULES = "لینک همیشه آخرین نسخه‌ی برنامه را نشان می‌دهد. حداکثر ۳۰ روز پس از ساخت برنامه، یا ۷ روز بدون بازدیدِ مربی و ورزشکار، منقضی می‌شود."


def expires_at(p: Program) -> datetime | None:
    if not p.share_token:
        return None
    return min(as_utc(p.created_at) + MAX_AGE, as_utc(p.share_active_at) + IDLE)


def alive(p: Program) -> bool:
    end = expires_at(p)
    return end is not None and utcnow() < end


def touch(p: Program) -> None:
    """فعالیت واقعی؛ لینکِ منقضی‌شده را زنده نمی‌کند."""
    if alive(p):
        p.share_active_at = utcnow()


def create(p: Program) -> str:
    if ps.is_building(p):
        raise ps.ProgramError("ابتدا برنامه را تأیید و ذخیره کنید.")
    if utcnow() >= as_utc(p.created_at) + MAX_AGE:
        raise ps.ProgramError("بیش از ۳۰ روز از ساخت این برنامه گذشته است.")
    if not base_url:
        raise ps.ProgramError("وب‌سرور روشن نیست (PUBLIC_BASE_URL).")
    if not alive(p):   # لینک منقضی دوباره زنده نمی‌شود؛ توکن تازه
        p.share_token = secrets.token_urlsafe(24)
    p.share_active_at = utcnow()
    return f"{base_url}/p/{p.share_token}"


async def delete_plan(session, p: Program) -> None:
    """حذف فوری برنامه با وابسته‌هایش؛ کتابخانه و سوابق مالی دست نمی‌خورند."""
    await session.execute(delete(WorkoutLog).where(WorkoutLog.program_id == p.id))
    p.items.clear()   # delete-orphan
    await session.flush()
    await session.refresh(p, ["days"])
    await ps._drop_days(session, list(p.days))
    await session.delete(p)
    await session.flush()
