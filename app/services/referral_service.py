"""سیستم معرفی: هر مربی یک کد یکتا دارد؛ پاداش پس از اولین خرید تأییدشده‌ی کاربر معرفی‌شده.

سطح پاداش بر اساس تعداد معرفی‌های واجدشرایطِ معرف تعیین می‌شود:
اولی ۱۰۰٬۰۰۰، دومی ۱۵۰٬۰۰۰، سومی و بعدی ۲۰۰٬۰۰۰ تومان — برای هر دو طرف.
پرداخت هر دو پاداش در یک تراکنش دیتابیس انجام می‌شود و با ref یکتا از پردازش دوباره جلوگیری می‌شود.
"""
from __future__ import annotations

import secrets

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, Invoice, InvoiceStatus, Referral, Role, User
from app.security.audit import record_audit
from app.services import wallet_service as wallet
from app.utils.dates import utcnow

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # بدون حروف/اعداد گیج‌کننده
REWARD_TIERS = {1: 100_000, 2: 150_000}
REWARD_DEFAULT = 200_000
RULES = ("با کد معرف، پس از اولین خرید تأییدشده‌ی کاربر جدید، به هر دو طرف اعتبار کیف پول داده می‌شود: "
         "معرفی اول ۱۰۰٬۰۰۰، دومی ۱۵۰٬۰۰۰ و سومی و بعد از آن ۲۰۰٬۰۰۰ تومان. "
         "کد خودتان را نمی‌توانید استفاده کنید و هر کاربر فقط یک بار معرفی می‌شود.")


class ReferralError(Exception):
    pass


def reward_for(n: int) -> int:
    """مبلغ پاداش برای n-امین معرفی واجدشرایط (۱ به بعد)."""
    return REWARD_TIERS.get(n, REWARD_DEFAULT)


def _normalize(raw: str) -> str:
    return "".join((raw or "").upper().split())


def _new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


async def get_or_create_code(session: AsyncSession, coach: Coach) -> str:
    if coach.referral_code:
        return coach.referral_code
    for _ in range(20):
        code = _new_code()
        exists = (await session.execute(select(Coach.id).where(Coach.referral_code == code))).first()
        if exists is None:
            # UPDATE شرطی: اگر هم‌زمان ساخته شد، کد بازنده دوباره امتحان می‌کند
            res = await session.execute(
                update(Coach).where(Coach.id == coach.id, Coach.referral_code.is_(None))
                .values(referral_code=code).execution_options(synchronize_session=False)
            )
            await session.refresh(coach, ["referral_code"])
            if res.rowcount == 1 or coach.referral_code:
                return coach.referral_code or code
    raise ReferralError("ساخت کد معرف ناموفق بود؛ دوباره تلاش کنید.")


def referral_link(code: str, bot_username: str = "imfitcoach_bot") -> str:
    return f"https://t.me/{bot_username}?start=ref_{code}"


async def find_coach_by_code(session: AsyncSession, raw: str) -> Coach | None:
    code = _normalize(raw)
    if not code:
        return None
    return (await session.execute(select(Coach).where(Coach.referral_code == code))).scalar_one_or_none()


async def _has_approved_purchase(session: AsyncSession, user_id: int) -> bool:
    coach = (await session.execute(select(Coach).where(Coach.user_id == user_id))).scalar_one_or_none()
    if coach is None:
        return False
    return (await session.execute(
        select(Invoice.id).where(Invoice.coach_id == coach.id, Invoice.status == InvoiceStatus.APPROVED).limit(1)
    )).first() is not None


async def apply_code(session: AsyncSession, user: User, raw: str) -> Referral:
    """ثبت کد معرف برای کاربر جدید (پیش از اولین خرید)."""
    code = _normalize(raw)
    referrer = await find_coach_by_code(session, code)
    if referrer is None:
        raise ReferralError("کد معرف معتبر نیست.")
    if referrer.user_id == user.id:
        raise ReferralError("نمی‌توانید کد معرف خودتان را استفاده کنید.")
    if user.role is not None:
        raise ReferralError("کد معرف فقط برای کاربران جدید (پیش از فعال‌شدن) قابل استفاده است.")
    existing = (await session.execute(
        select(Referral).where(Referral.referred_user_id == user.id)
    )).scalar_one_or_none()
    if existing is not None:
        if existing.referrer_coach_id == referrer.id and existing.status == "PENDING":
            return existing
        raise ReferralError("کد معرف قبلاً برای حساب شما ثبت شده است.")
    if await _has_approved_purchase(session, user.id):
        raise ReferralError("کد معرف باید پیش از اولین خرید ثبت شود.")
    ref = Referral(referrer_coach_id=referrer.id, referred_user_id=user.id,
                   code=referrer.referral_code or code, status="PENDING")
    session.add(ref)
    await session.flush()
    await record_audit(session, action="referral.applied", actor_user_id=user.id,
                       actor_telegram_id=user.telegram_id, target_type="referral", target_id=ref.id,
                       details={"referrer_coach_id": referrer.id})
    return ref


async def get_for_user(session: AsyncSession, user_id: int) -> Referral | None:
    return (await session.execute(
        select(Referral).where(Referral.referred_user_id == user_id)
    )).scalar_one_or_none()


async def list_for_coach(session: AsyncSession, coach_id: int, limit: int = 50) -> list[Referral]:
    return list((await session.execute(
        select(Referral).where(Referral.referrer_coach_id == coach_id)
        .order_by(Referral.id.desc()).limit(limit)
    )).scalars().all())


async def qualified_count(session: AsyncSession, coach_id: int) -> int:
    return int((await session.execute(
        select(func.count()).select_from(Referral).where(
            Referral.referrer_coach_id == coach_id, Referral.status == "REWARDED")
    )).scalar_one())


async def qualify_for_invoice(session: AsyncSession, invoice: Invoice) -> Referral | None:
    """پس از تأیید اولین خرید کاربرِ معرفی‌شده: پاداش هر دو طرف را یک‌بار پرداخت می‌کند."""
    user = invoice.coach.user
    pending = await get_for_user(session, user.id)
    if pending is None or pending.status != "PENDING":
        return None
    if pending.referrer_coach_id == invoice.coach_id:   # دفاع در برابر خودمعرفی
        return None
    # فقط اولین خرید تأییدشده واجد شرایط است
    earlier = (await session.execute(
        select(Invoice.id).where(
            Invoice.coach_id == invoice.coach_id, Invoice.status == InvoiceStatus.APPROVED,
            Invoice.id != invoice.id,
        ).limit(1)
    )).first()
    if earlier is not None:
        return None
    # قفل ردیف معرف تا دو معرفی هم‌زمان یک سطح پاداش نگیرند (PostgreSQL؛ SQLite خودش نوشتن را سریال می‌کند)
    await session.execute(select(Coach.id).where(Coach.id == pending.referrer_coach_id).with_for_update())
    prior = await qualified_count(session, pending.referrer_coach_id)
    amount = reward_for(prior + 1)
    # قفل منطقی: فقط یک بار PENDING → REWARDED
    res = await session.execute(
        update(Referral).where(Referral.id == pending.id, Referral.status == "PENDING")
        .values(status="REWARDED", first_invoice_id=invoice.id, reward_amount=amount,
                qualified_at=utcnow()).execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:
        return None
    await session.refresh(pending)
    # هر دو پاداش در همین تراکنش؛ خطا در هر کدام کل تراکنش را برمی‌گرداند
    await wallet.apply(session, pending.referrer_coach_id, amount, "referral_reward",
                       ref=f"ref:{pending.id}:referrer", description=f"پاداش معرفی #{pending.id}",
                       referral_id=pending.id)
    await wallet.apply(session, invoice.coach_id, amount, "referral_reward",
                       ref=f"ref:{pending.id}:referred", description=f"پاداش کد معرف #{pending.id}",
                       referral_id=pending.id)
    await record_audit(session, action="referral.rewarded", actor_user_id=None,
                       target_type="referral", target_id=pending.id,
                       details={"referrer_coach_id": pending.referrer_coach_id,
                                "referred_coach_id": invoice.coach_id, "amount": amount,
                                "invoice_id": invoice.id})
    return pending


async def reverse_for_invoice(session: AsyncSession, invoice_id: int,
                              actor_user_id: int | None = None) -> Referral | None:
    """اگر خریدِ واجدشرایط برگشت خورد: پاداش هر دو طرف تا سقف موجودی پس گرفته می‌شود."""
    ref = (await session.execute(
        select(Referral).where(Referral.first_invoice_id == invoice_id, Referral.status == "REWARDED")
    )).scalar_one_or_none()
    if ref is None:
        return None
    res = await session.execute(
        update(Referral).where(Referral.id == ref.id, Referral.status == "REWARDED")
        .values(status="REVERSED").execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:
        return None
    await session.refresh(ref)
    amount = int(ref.reward_amount or 0)
    if amount > 0:
        for key, coach_id in (("referrer", ref.referrer_coach_id), ("referred", None)):
            if coach_id is None:
                inv = await session.get(Invoice, invoice_id)
                coach_id = inv.coach_id if inv else None
            if coach_id is None:
                continue
            await wallet.try_debit_capped(
                session, coach_id, amount, "referral_reversal",
                ref=f"refrev:{ref.id}:{key}", description=f"برگشت پاداش معرفی #{ref.id}",
                referral_id=ref.id, actor_user_id=actor_user_id)
    await record_audit(session, action="referral.reversed", actor_user_id=actor_user_id,
                       target_type="referral", target_id=ref.id,
                       details={"invoice_id": invoice_id, "amount": amount})
    return ref
