"""کدهای فعال‌سازی مربی و دعوت ورزشکار: تک‌مصرف، دائمی (بدون انقضا)، قابل ابطال."""
from __future__ import annotations

import hashlib
import re
import secrets
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.locks import lock_user
from app.database.models import (
    ActivationCode, Athlete, CodeAttempt, CodeKind, CodeStatus, Coach, CoachAthlete,
    Invoice, InvoiceStatus, Plan, Role, User,
)
from app.security.audit import record_audit
from app.utils.dates import as_utc, utcnow

DEMO_DAYS = 3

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
        try:
            async with session.begin_nested():
                session.add(ActivationCode(
                    code_hash=_hash(code), hint=code[-4:], kind=kind,
                    created_by_user_id=created_by_user_id, coach_id=coach_id,
                ))
                await session.flush()
            break
        except IntegrityError:
            continue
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


async def redeem(session: AsyncSession, user: User, raw_code: str, *,
                 admin_ids: frozenset[int]) -> tuple[Role, int | None]:
    """کد را مصرف می‌کند. خروجی: (نقش جدید، coach_id مربی برای دعوت).

    مصرف اتمی است: UPDATE شرطی روی status=ACTIVE؛ دو درخواست هم‌زمان نمی‌توانند هر دو موفق شوند.
    """
    # Lock and re-read: the same person redeeming two codes at once must not get both.
    await lock_user(session, user.id)
    await session.refresh(user, ["role", "is_active"])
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
    if row.expires_at is not None and as_utc(row.expires_at) <= utcnow():
        raise CodeError("مهلت این کد تمام شده است.")

    if row.kind == CodeKind.ATHLETE_INVITE:
        coach = await session.get(Coach, row.coach_id)
        if coach is None or not coach.user.is_active:
            raise CodeError("مربی این دعوت‌نامه در دسترس نیست.")

    own = (await session.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
    if (own is not None and row.kind == CodeKind.COACH_ACTIVATION
            and (own.demo_started_at is not None or own.demo_cleaned_at is not None)):
        raise CodeError("دوره‌ی آزمایشی برای این حساب قبلاً فعال شده است.")
    if own is not None and row.kind == CodeKind.ATHLETE_INVITE:
        if (await session.execute(select(Invoice.id).where(
                Invoice.coach_id == own.id, Invoice.status == InvoiceStatus.RECEIPT_SENT).limit(1))).first():
            raise CodeError("رسید خرید اشتراک شما در انتظار بررسی است؛ تا اعلام نتیجه کد دعوت ثبت نمی‌شود.")
        from app.services import payment_service
        for invoice_id in (await session.execute(select(Invoice.id).where(
                Invoice.coach_id == own.id, Invoice.status == InvoiceStatus.PENDING))).scalars().all():
            await payment_service.cancel(session, invoice_id, coach_id=own.id)   # refunds the wallet share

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
        if own is None:
            session.add(coach)
            await session.flush()
        from app.services import credit_service, settings_service, user_service
        from app.services.subscription_service import grant_days
        await user_service.ensure_personal_code(session, user)
        if not coach.referral_code:
            coach.referral_code = user.personal_code
        now = utcnow()
        coach.demo_started_at = now
        coach.demo_expires_at = now + timedelta(days=DEMO_DAYS)
        # دوره‌ی آزمایشی دقیقاً از لحظه‌ی مصرف دعوت شروع می‌شود: سه روز کامل.
        await grant_days(session, coach.id, DEMO_DAYS, Plan.TRIAL)
        demo_credits = int(await settings_service.get_value(session, "demo_credits"))
        if demo_credits > 0:
            await credit_service.add(session, coach.id, demo_credits, "demo", f"demo:{coach.id}")
        await record_audit(session, action="coach.activated", actor_user_id=user.id,
                           actor_telegram_id=user.telegram_id, target_type="coach", target_id=coach.id,
                           details={"demo_days": DEMO_DAYS, "demo_expires_at": coach.demo_expires_at.isoformat()})
        await record_audit(session, action="demo.activated", actor_user_id=user.id,
                           actor_telegram_id=user.telegram_id, target_type="coach", target_id=coach.id,
                           details={"demo_days": DEMO_DAYS})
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
