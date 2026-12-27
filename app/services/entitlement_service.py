"""دسترسی متمرکز و سهمیه‌های مربی.

این سرویس تنها مرجع تصمیم‌گیری دربارهٔ وضعیت دسترسی مربی است.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach
from app.services import export_quota_service as eqs, subscription_service as subs
from app.utils.dates import as_utc, utcnow


@dataclass(frozen=True)
class Entitlements:
    is_admin: bool
    has_coach_account: bool
    demo_active: bool
    paid_active: bool
    access_state: str  # none | demo | paid | expired
    access_expires_at: datetime | None
    credits_remaining: int
    exports_remaining_today: int
    can_manage_profile: bool = True
    can_access_exercise_library: bool = True
    can_create_plan: bool = False
    can_edit_plan: bool = False
    can_share_plan_online: bool = False
    can_generate_offline_export: bool = False
    can_access_premium_features: bool = False


async def for_coach(session: AsyncSession, coach: Coach, *, is_admin: bool = False) -> Entitlements:
    now = utcnow()
    demo_active = (
        coach.demo_expires_at is not None
        and coach.demo_converted_at is None
        and as_utc(coach.demo_expires_at) > now
    )
    paid_active = (not demo_active) and await subs.is_active(session, coach.id)
    if demo_active:
        state = "demo"
    elif paid_active:
        state = "paid"
    elif coach.demo_expires_at is not None or await subs.active_until(session, coach.id) is not None:
        state = "expired"
    else:
        state = "none"
    expires = None
    if demo_active:
        expires = as_utc(coach.demo_expires_at)
    elif paid_active:
        expires = await subs.active_until(session, coach.id)
    from app.services import credit_service
    credits = await credit_service.balance(session, coach.id)
    exports = 0
    if paid_active:
        exports = await eqs.remaining_today(session, coach.id)
    can_create = demo_active or paid_active
    can_export = paid_active
    return Entitlements(
        is_admin=is_admin,
        has_coach_account=True,
        demo_active=demo_active,
        paid_active=paid_active,
        access_state=state,
        access_expires_at=expires,
        credits_remaining=credits,
        exports_remaining_today=exports,
        can_manage_profile=True,
        can_access_exercise_library=True,
        can_create_plan=can_create,
        can_edit_plan=can_create,
        can_share_plan_online=can_create,
        can_generate_offline_export=can_export,
        can_access_premium_features=paid_active,
    )


async def require(session: AsyncSession, coach: Coach, permission: str) -> None:
    e = await for_coach(session, coach)
    if not getattr(e, permission, False):
        raise PermissionError("این قابلیت در دسترس نیست.")