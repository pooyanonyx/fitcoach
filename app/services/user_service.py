from __future__ import annotations

import secrets

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Athlete, Coach, CreditEntry, Invoice, InvoiceStatus, Role, Subscription, User,
)
from app.security.audit import record_audit

CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def normalize_personal_code(raw: str | None) -> str:
    return "".join((raw or "").upper().split())


async def _code_in_use(session: AsyncSession, code: str) -> bool:
    if (await session.execute(select(User.id).where(User.personal_code == code))).first():
        return True
    return (await session.execute(select(Coach.id).where(Coach.referral_code == code))).first() is not None


async def _new_unique_code(session: AsyncSession) -> str:
    for _ in range(30):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        if not await _code_in_use(session, code):
            return code
    raise RuntimeError("generating personal code failed")


async def ensure_personal_code(session: AsyncSession, user: User) -> str:
    """کد شخصی دائمی کاربر را برمی‌گرداند و در صورت نبودن می‌سازد (بدون تغییر کد موجود)."""
    coach = (await session.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
    if user.personal_code:
        code = user.personal_code
    elif coach is not None and coach.referral_code:
        code = coach.referral_code           # کد معرف قدیمی مربی حفظ می‌شود
    else:
        code = await _new_unique_code(session)
    if user.personal_code != code:
        user.personal_code = code
    if coach is not None and not coach.referral_code:
        coach.referral_code = code
    await session.flush()
    return code


async def find_user_by_code(session: AsyncSession, raw: str | None) -> User | None:
    """جستجوی دقیق کاربر با کد شخصی یا کد معرف مربی."""
    code = normalize_personal_code(raw)
    if not code:
        return None
    user = (await session.execute(select(User).where(User.personal_code == code))).scalar_one_or_none()
    if user is not None:
        return user
    return (await session.execute(
        select(User).join(Coach, Coach.user_id == User.id).where(Coach.referral_code == code)
    )).scalar_one_or_none()


async def _get_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    return (
        await session.execute(select(User).where(User.telegram_id == telegram_id))
    ).scalar_one_or_none()


async def _role_from_data(session: AsyncSession, user: User) -> Role | None:
    """نقش حساب پس از حذف از مدیران. ردیف مربیِ تنها با فاکتورِ پرداخت‌نشده دسترسی نمی‌دهد."""
    coach_id = (await session.execute(select(Coach.id).where(Coach.user_id == user.id))).scalar_one_or_none()
    if coach_id is not None:
        evidence = (   # هر چیزی که فقط برای مربیِ فعال‌شده ثبت می‌شود
            select(Subscription.id).where(Subscription.coach_id == coach_id),
            select(CreditEntry.id).where(CreditEntry.coach_id == coach_id),
            select(Invoice.id).where(Invoice.coach_id == coach_id, Invoice.status == InvoiceStatus.APPROVED),
        )
        for query in evidence:
            if (await session.execute(query.limit(1))).first():
                return Role.COACH
    if (await session.execute(select(Athlete.id).where(Athlete.user_id == user.id))).first():
        return Role.ATHLETE
    return None


async def get_or_create_user(
    session: AsyncSession,
    *,
    telegram_id: int,
    full_name: str | None,
    username: str | None,
    admin_ids: frozenset[int],
) -> User:
    """کاربر را از روی شناسه‌ی تأییدشده‌ی تلگرام پیدا یا ایجاد می‌کند.

    شناسه فقط از context رسمی تلگرام می‌آید، هرگز از متن پیام کاربر.
    هر کاربر در همان لحظه‌ی ثبت، کد شخصی یکتای دائمی می‌گیرد.
    """
    full_name = full_name[:200] if full_name else None
    username = username[:64] if username else None

    user = await _get_by_telegram_id(session, telegram_id)
    if user is None:
        insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
        for _ in range(5):
            # ON CONFLICT: دو درخواست هم‌زمان از یک کاربر جدید خطا نمی‌دهند و تراکنش فراخوان‌کننده دست‌نخورده می‌ماند.
            await session.execute(insert(User).values(
                telegram_id=telegram_id,
                role=Role.ADMIN if telegram_id in admin_ids else None,
                full_name=full_name,
                username=username,
                personal_code=await _new_unique_code(session),
            ).on_conflict_do_nothing())
            user = await _get_by_telegram_id(session, telegram_id)
            if user is not None:
                break
        else:  # pragma: no cover
            raise RuntimeError("creating user failed")

    if user.full_name != full_name:
        user.full_name = full_name
    if user.username != username:
        user.username = username

    # همگام‌سازی نقش ادمین با تنظیمات امن
    if telegram_id in admin_ids and user.role != Role.ADMIN:
        user.role = Role.ADMIN
        await record_audit(
            session, action="admin.granted", actor_user_id=user.id,
            actor_telegram_id=telegram_id, target_type="user", target_id=user.id,
        )
    elif telegram_id not in admin_ids and user.role == Role.ADMIN:
        user.role = await _role_from_data(session, user)
        await record_audit(
            session, action="admin.revoked", actor_user_id=user.id,
            actor_telegram_id=telegram_id, target_type="user", target_id=user.id,
        )
    await ensure_personal_code(session, user)
    await session.flush()
    return user
