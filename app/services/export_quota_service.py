"""سهمیه‌ی روزانه‌ی خروجی آفلاین برای مربیان پولی.

هر مربی حداکثر یک خروجی موفق در روز دارد. خروجی ناموفق یا لغو شده سهمیه را مصرف نمی‌کند.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ExportQuota
from app.utils.dates import TEHRAN, as_utc, utcnow

# A pending row older than this came from a crashed/interrupted export and must
# not block the coach's daily quota for the rest of the day.
STALE_PENDING = timedelta(minutes=10)


class ExportQuotaError(Exception):
    pass


async def _today() -> date:
    """Daily quota resets at local (Tehran) midnight, like the admin dashboard."""
    return utcnow().astimezone(TEHRAN).date()


async def _claim(session: AsyncSession, row: ExportQuota, kind: str) -> ExportQuota:
    if row.status == "completed":
        raise ExportQuotaError("امروز یک خروجی آفلاین گرفته‌اید؛ سهمیه فردا تجدید می‌شود.")
    if row.status == "pending":
        started = as_utc(row.created_at) if row.created_at is not None else None
        if started is not None and utcnow() - started < STALE_PENDING:
            raise ExportQuotaError("یک خروجی در حال آماده‌سازی است؛ کمی صبر کنید.")
        # Stale pending (e.g. process crashed mid-export) or failed: reuse the row.
    row.status = "pending"
    row.kind = kind
    row.completed_at = None
    row.created_at = utcnow()
    await session.flush()
    return row


async def reserve(session: AsyncSession, coach_id: int, kind: str) -> ExportQuota:
    """یک سهمیه‌ی روزانه را به‌صورت اتمی رزرو می‌کند.

    اگر امروز خروجی موفق داشته باشد یا یک خروجی در حال انجام باشد، خطا می‌دهد.
    """
    day = (await _today())
    row = (await session.execute(
        select(ExportQuota).where(ExportQuota.coach_id == coach_id, ExportQuota.day == day)
        .with_for_update()
    )).scalar_one_or_none()
    if row is not None:
        return await _claim(session, row, kind)
    try:
        async with session.begin_nested():
            row = ExportQuota(coach_id=coach_id, day=day, status="pending", kind=kind, created_at=utcnow())
            session.add(row)
            await session.flush()
            return row
    except IntegrityError:
        # request concurrently created the row
        row = (await session.execute(
            select(ExportQuota).where(ExportQuota.coach_id == coach_id, ExportQuota.day == day)
            .with_for_update()
        )).scalar_one()
        return await _claim(session, row, kind)


async def complete(session: AsyncSession, row: ExportQuota) -> None:
    row.status = "completed"
    row.completed_at = utcnow()
    await session.flush()


async def fail(session: AsyncSession, row: ExportQuota) -> None:
    row.status = "failed"
    await session.flush()


async def release(session: AsyncSession, row_id: int) -> None:
    """A committed reservation whose export failed: give the quota back, durably."""
    await session.execute(update(ExportQuota).where(ExportQuota.id == row_id, ExportQuota.status == "pending")
                          .values(status="failed"))
    await session.commit()


async def remaining_today(session: AsyncSession, coach_id: int) -> int:
    day = (await _today())
    row = (await session.execute(
        select(ExportQuota).where(ExportQuota.coach_id == coach_id, ExportQuota.day == day)
    )).scalar_one_or_none()
    if row is None or row.status != "completed":
        return 1
    return 0
