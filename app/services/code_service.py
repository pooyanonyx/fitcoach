"""کدهای فعال‌سازی مربی و دعوت ورزشکار: تک‌مصرف، دائمی (بدون انقضا)، قابل ابطال."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    ActivationCode, Athlete, CodeAttempt, CodeKind, CodeStatus, Coach, CoachAthlete,
    Invoice, InvoiceStatus, Plan, Role, User,
)
from app.security.audit import record_audit
from app.utils.dates import utcnow

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # بدون نویسه‌های گیج‌کننده
PREFIX = {CodeKind.COACH_ACTIVATION: "C", CodeKind.ATHLETE_INVITE: "A"}
MAX_FAILS = 5
FAIL_WINDOW = timedelta(minutes=15)


class CodeError(Exception):
    """پیام فارسی قابل نمایش به کاربر."""


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def normalize(raw: str) -> str:
    return re.sub(r"[\s\-_]", "", raw or "").upper()


def looks_like_code(raw: str) -> bool:
    return bool(re.fullmatch(r"[CA][A-Z2-9]{16}", normalize(raw)))


def display(code: str) -> str:
    return f"{code[0]}-{code[1:5]}-{code[5:9]}-{code[9:13]}-{code[13:]}"


async def create_code(
    session: AsyncSession, *, kind: CodeKind, created_by_user_id: int, coach_id: int | None = None
) -> str:
    """کد خام فقط همین یک‌بار برگردانده می‌شود؛ در DB فقط هش آن می‌ماند."""
    for _ in range(5):
        code = PREFIX[kind] + "".join(secrets.choice(_ALPHABET) for _ in range(16))
        session.add(ActivationCode(
            code_hash=_hash(code), hint=code[-4:], kind=kind,
            created_by_user_id=created_by_user_id, coach_id=coach_id,
        ))
        try:
            await session.flush()
            break
        except IntegrityError:
            await session.rollback()
    else:  # pragma: no cover
        raise RuntimeError("code generation failed")
    await record_audit(
        session, action="code.created", actor_user_id=created_by_user_id,
        target_type="code", details={"kind": kind.value, "hint": code[-4:]},
    )
    return code


async def revoke_code(session: AsyncSession, code_id: int, actor_user_id: int, *, coach_id: int | None = None) -> bool:
    """فقط کد ACTIVE باطل می‌شود. اگر coach_id بدهید فقط دعوت‌های همان مربی."""
    stmt = update(ActivationCode).where(
        ActivationCode.id == code_id, ActivationCode.status == CodeStatus.ACTIVE
    )
    if coach_id is not None:
        stmt = stmt.where(
            ActivationCode.coach_id == coach_id, ActivationCode.kind == CodeKind.ATHLETE_INVITE
        )
    res = await session.execute(stmt.values(status=CodeStatus.REVOKED, revoked_at=utcnow()))
    if res.rowcount != 1:
        return False
    await record_audit(session, action="code.revoked", actor_user_id=actor_user_id,
                       target_type="code", target_id=code_id)
    return True


async def _recent_failures(session: AsyncSession, telegram_id: int) -> int:
    since = utcnow() - FAIL_WINDOW
    return (await session.execute(
        select(func.count()).select_from(CodeAttempt)
        .where(CodeAttempt.telegram_id == telegram_id, CodeAttempt.created_at >= since)
    )).scalar_one()


async def redeem(session: AsyncSession, user: User, raw_code: str, *, admin_ids: frozenset[int],
                 trial_days: int = 0) -> tuple[Role, int | None]:
    """کد را مصرف می‌کند. خروجی: (نقش جدید، coach_id مربی برای دعوت).

    مصرف اتمی است: UPDATE شرطی روی status=ACTIVE؛ دو درخواست هم‌زمان نمی‌توانند هر دو موفق شوند.
    """
    if user.telegram_id in admin_ids:
        raise CodeError("ادمین نیازی به کد ندارد.")
    if user.role is not None:
        raise CodeError("حساب شما قبلاً فعال شده است.")
    if not user.is_active:
        raise CodeError("حساب شما غیرفعال است.")
    if await _recent_failures(session, user.telegram_id) >= MAX_FAILS:
        raise CodeError("تلاش ناموفق زیاد بود. ۱۵ دقیقه بعد دوباره امتحان کنید.")

    code = normalize(raw_code)
    row = None
    if looks_like_code(code):
        row = (await session.execute(
            select(ActivationCode).where(ActivationCode.code_hash == _hash(code))
        )).scalar_one_or_none()
    if row is None:
        session.add(CodeAttempt(telegram_id=user.telegram_id))
        await session.commit()  # ثبت شکست حتی با rollback بعدی حفظ شود
        raise CodeError("کد نامعتبر است.")
    if row.status == CodeStatus.USED:
        raise CodeError("این کد قبلاً استفاده شده است.")
    if row.status == CodeStatus.REVOKED:
        raise CodeError("این کد باطل شده است.")

    if row.kind == CodeKind.ATHLETE_INVITE:
        coach = await session.get(Coach, row.coach_id)
        if coach is None or not coach.user.is_active:
            raise CodeError("مربی این دعوت‌نامه در دسترس نیست.")

    own = (await session.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
    if own is not None and row.kind == CodeKind.ATHLETE_INVITE:
        if (await session.execute(select(Invoice.id).where(
                Invoice.coach_id == own.id, Invoice.status == InvoiceStatus.RECEIPT_SENT).limit(1))).first():
            raise CodeError("رسید خرید اشتراک شما در انتظار بررسی است؛ تا اعلام نتیجه کد دعوت ثبت نمی‌شود.")
        await session.execute(update(Invoice).where(
            Invoice.coach_id == own.id, Invoice.status == InvoiceStatus.PENDING)
            .values(status=InvoiceStatus.CANCELLED))

    claimed = await session.execute(
        update(ActivationCode)
        .where(ActivationCode.id == row.id, ActivationCode.status == CodeStatus.ACTIVE)
        .values(status=CodeStatus.USED, used_by_user_id=user.id, used_at=utcnow())
    )
    if claimed.rowcount != 1:
        raise CodeError("این کد قبلاً استفاده شده است.")

    if row.kind == CodeKind.COACH_ACTIVATION:
        user.role = Role.COACH
        coach = own or Coach(user_id=user.id)
        session.add(coach)
        await session.flush()
        if trial_days > 0:
            from app.services.subscription_service import grant_days
            await grant_days(session, coach.id, trial_days, Plan.TRIAL)
        await record_audit(session, action="coach.activated", actor_user_id=user.id,
                           actor_telegram_id=user.telegram_id, target_type="coach", target_id=coach.id)
        return Role.COACH, None

    user.role = Role.ATHLETE
    athlete = Athlete(user_id=user.id)
    session.add(athlete)
    await session.flush()
    session.add(CoachAthlete(coach_id=row.coach_id, athlete_id=athlete.id))
    await session.flush()
    await record_audit(session, action="athlete.joined", actor_user_id=user.id,
                       actor_telegram_id=user.telegram_id, target_type="athlete", target_id=athlete.id,
                       details={"coach_id": row.coach_id})
    return Role.ATHLETE, row.coach_id


async def list_codes(session: AsyncSession, *, kind: CodeKind, coach_id: int | None = None,
                     offset: int = 0, limit: int = 8):
    stmt = select(ActivationCode).where(ActivationCode.kind == kind)
    if coach_id is not None:
        stmt = stmt.where(ActivationCode.coach_id == coach_id)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(
        stmt.order_by(ActivationCode.id.desc()).offset(offset).limit(limit)
    )).scalars().all()
    return rows, total
