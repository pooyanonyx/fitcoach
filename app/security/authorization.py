"""مرکز تصمیم‌گیری دسترسی. همه‌ی بررسی‌ها در بک‌اند انجام می‌شود، نه با مخفی کردن دکمه."""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, CoachAthlete, Role


INACTIVE = "دسترسی شما به ربات غیرفعال شده است. برای پیگیری با مدیر تماس بگیرید."


class PermissionDenied(Exception):
    """کاربر اجازه‌ی انجام این عملیات را ندارد."""


@dataclass(frozen=True)
class AuthContext:
    telegram_id: int
    user_id: int | None
    role: Role | None
    is_active: bool = True


def resolve_role(
    telegram_id: int,
    db_role: Role | None,
    admin_ids: frozenset[int],
    is_active: bool = True,
) -> Role | None:
    """نقش مؤثر کاربر.

    - ادمین بودن فقط از تنظیمات امن (ADMIN_IDS) می‌آید.
    - اگر در دیتابیس ADMIN ثبت شده ولی دیگر در ADMIN_IDS نیست، نقش معتبر نیست.
    - کاربر غیرفعال (مسدود) هیچ نقشی ندارد، مگر ادمین تنظیمات.
    """
    if telegram_id in admin_ids:
        return Role.ADMIN
    if not is_active:
        return None
    if db_role == Role.ADMIN:
        return None
    return db_role


def require_role(ctx: AuthContext, *allowed: Role) -> None:
    if ctx.role is None or ctx.role not in allowed:
        raise PermissionDenied("دسترسی غیرمجاز.")


async def coach_can_access_athlete(
    session: AsyncSession, coach_user_id: int, athlete_id: int
) -> bool:
    """آیا این ورزشکار متعلق به این مربی است؟ (جداسازی داده‌ی مربی‌ها)"""
    stmt = (
        select(CoachAthlete.id)
        .join(Coach, Coach.id == CoachAthlete.coach_id)
        .where(Coach.user_id == coach_user_id, CoachAthlete.athlete_id == athlete_id)
        .limit(1)
    )
    return (await session.execute(stmt)).first() is not None


async def require_coach_athlete_access(
    session: AsyncSession, ctx: AuthContext, athlete_id: int
) -> None:
    require_role(ctx, Role.COACH)
    if ctx.user_id is None or not await coach_can_access_athlete(
        session, ctx.user_id, athlete_id
    ):
        raise PermissionDenied("این ورزشکار متعلق به شما نیست.")
