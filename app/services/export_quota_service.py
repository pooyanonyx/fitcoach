"""سهمیه‌ی روزانه‌ی خروجی آفلاین برای مربیان پولی.

هر مربی حداکثر یک خروجی موفق در روز دارد. خروجی ناموفق یا لغو شده سهمیه را مصرف نمی‌کند.
"""
from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ExportQuota
from app.utils.dates import TEHRAN, utcnow


class ExportQuotaError(Exception):
    pass


async def _today() -> date:
    """Daily quota resets at local (Tehran) midnight, like the admin dashboard."""
    return utcnow().astimezone(TEHRAN).date()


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
        if row.status == "completed":
            raise ExportQuotaError("امروز یک خروجی آفلاین گرفته‌اید؛ سهمیه فردا تجدید می‌شود.")
        if row.status == "pending":
            raise ExportQuotaError("یک خروجی در حال آماده‌سازی است؛ کمی صبر کنید.")
        # failed/expired: reuse the row
        row.status = "pending"
        row.kind = kind
        row.completed_at = None
        await session.flush()
        return row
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
        if row.status == "completed":
            raise ExportQuotaError("امروز یک خروجی آفلاین گرفته‌اید؛ سهمیه فردا تجدید می‌شود.")
        if row.status == "pending":
            raise ExportQuotaError("یک خروجی در حال آماده‌سازی است؛ کمی صبر کنید.")
        row.status = "pending"
        row.kind = kind
        row.completed_at = None
        await session.flush()
        return row


async def complete(session: AsyncSession, row: ExportQuota) -> None:
    row.status = "completed"
    row.completed_at = utcnow()
    await session.flush()


async def fail(session: AsyncSession, row: ExportQuota) -> None:
    row.status = "failed"
    await session.flush()


async def remaining_today(session: AsyncSession, coach_id: int) -> int:
    day = (await _today())
    row = (await session.execute(
        select(ExportQuota).where(ExportQuota.coach_id == coach_id, ExportQuota.day == day)
    )).scalar_one_or_none()
    if row is None or row.status != "completed":
        return 1
    return 0
