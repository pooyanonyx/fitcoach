"""سیستم معرفی.

قواعد جدید:
- کد معرف فقط هنگام خرید وارد و اعمال می‌شود؛ صرف واردکردن کد هیچ ردیف/پاداشی نمی‌سازد.
- پاداش فقط پس از تأیید پرداخت توسط ادمین پرداخت می‌شود؛ فاکتور در انتظار/رد/لغو/منقضی پاداشی ندارد.
- معرف: پاداش پلکانی: اولی ۱۰۰٬۰۰۰، دومی ۱۵۰٬۰۰۰، سومی و هر معرفی بعدی ۲۰۰٬۰۰۰ تومان (بدون سقف تعداد).
- خریدار معرفی‌شده: همیشه و دقیقاً ۱۰۰٬۰۰۰ تومان، بدون افزایش پلکانی.
- هر کاربر حداکثر یک بار پاداش معرفی می‌گیرد؛ خودمعرفی و پاداش تکراری مسدود است.
- پرداخت هر دو پاداش در یک تراکنش دیتابیس با ref یکتا انجام می‌شود.
"""
from __future__ import annotations

import secrets

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, Invoice, InvoiceStatus, Referral, Role, User
from app.security.audit import record_audit
from app.services import wallet_service as wallet
from app.utils.dates import utcnow

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
REWARD_TIERS = {1: 100_000, 2: 150_000}
REWARD_DEFAULT = 200_000
BUYER_REWARD = 100_000
RULES = ("کد معرف را هنگام خرید وارد کنید. پس از تأیید پرداخت، معرفِ شما پاداش پلکانی می‌گیرد "
         "(اولی ۱۰۰٬۰۰۰، دومی ۱۵۰٬۰۰۰، و از سومی به بعد برای هر معرفی ۲۰۰٬۰۰۰ تومان، بدون محدودیت تعداد) "
         "و شما همیشه ۱۰۰٬۰۰۰ تومان به کیف پول می‌گیرید. کد خودتان را نمی‌توانید استفاده کنید و هر کاربر فقط یک بار معرفی می‌شود.")


class ReferralError(Exception):
    pass


def reward_for(n: int) -> int:
    """مبلغ پاداش معرف برای n-امین معرفی موفق (۱ به بعد)."""
    return REWARD_TIERS.get(n, REWARD_DEFAULT)


def _normalize(raw: str) -> str:
    return "".join((raw or "").upper().split())


def normalize_code(raw: str | None) -> str:
    return _normalize(raw or "")


def _new_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(8))


async def get_or_create_code(session: AsyncSession, coach: Coach) -> str:
    """کد معرف مربی همان کد شخصی دائمی کاربر او است."""
    from app.services import user_service
    code = await user_service.ensure_personal_code(session, coach.user)
    if coach.referral_code != code:
        await session.execute(
            update(Coach).where(Coach.id == coach.id)
            .values(referral_code=code).execution_options(synchronize_session=False)
        )
        await session.refresh(coach, ["referral_code"])
    return code


def referral_link(code: str, bot_username: str = "imfitcoach_bot") -> str:
    return f"https://t.me/{bot_username}?start=ref_{code}"


async def find_coach_by_code(session: AsyncSession, raw: str) -> Coach | None:
    code = _normalize(raw)
    if not code:
        return None
    coach = (await session.execute(select(Coach).where(Coach.referral_code == code))).scalar_one_or_none()
    if coach is not None:
        return coach
    return (await session.execute(
        select(Coach).join(User, User.id == Coach.user_id).where(User.personal_code == code)
    )).scalar_one_or_none()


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


async def validate_for_purchase(session: AsyncSession, user: User, raw: str | None) -> tuple[Coach, str] | None:
    """اعتبارسنجی کد معرف برای خرید. هیچ رکورد/پاداشی نمی‌سازد."""
    code = _normalize(raw or "")
    if not code:
        return None
    referrer = await find_coach_by_code(session, code)
    if referrer is None:
        raise ReferralError("کد معرف معتبر نیست.")
    if referrer.user_id == user.id:
        raise ReferralError("نمی‌توانید کد معرف خودتان را استفاده کنید.")
    existing = await get_for_user(session, user.id)
    if existing is not None and existing.status in ("REWARDED", "REVERSED"):
        raise ReferralError("کد معرف قبلاً برای حساب شما استفاده شده است.")
    return referrer, code


async def get_active_code(session: AsyncSession, user: User) -> str | None:
    """کد معرف فعال ذخیره‌شده‌ی کاربر (نرمال‌شده) یا None."""
    code = _normalize(getattr(user, "active_referral_code", None) or "")
    if not code:
        return None
    # اگر کد دیگر به مربی معتبری اشاره نکند، آن را نادیده بگیر.
    if await find_coach_by_code(session, code) is None:
        return None
    return code


async def save_active_code(session: AsyncSession, user: User, raw: str | None) -> str:
    """کد معرف را به‌عنوان کد فعال ذخیره می‌کند (سبک Supercell Creator Code)."""
    code = _normalize(raw or "")
    if not code:
        raise ReferralError("کد معرف را وارد کنید.")
    referrer = await find_coach_by_code(session, code)
    if referrer is None:
        raise ReferralError("کد معرف معتبر نیست.")
    if referrer.user_id == user.id:
        raise ReferralError("نمی‌توانید کد معرف خودتان را استفاده کنید.")
    user.active_referral_code = code
    await session.flush()
    return code


async def clear_active_code(session: AsyncSession, user: User) -> None:
    user.active_referral_code = None
    await session.flush()


async def resolve_for_purchase(session: AsyncSession, user: User,
                              explicit: str | None = None) -> str | None:
    """کد معتبر برای خرید: اگر صریح داده شد همان، وگرنه کد فعال ذخیره‌شده."""
    raw = explicit
    if not raw or not str(raw).strip():
        raw = await get_active_code(session, user)
    if not raw:
        return None
    await validate_for_purchase(session, user, raw)  # may raise
    return _normalize(raw)


async def preview(session: AsyncSession, user: User, raw: str | None) -> dict | None:
    found = await validate_for_purchase(session, user, raw)
    if found is None:
        return None
    referrer, code = found
    return {"code": code, "buyer_reward": BUYER_REWARD,
            "referrer": referrer.display_name or referrer.user.full_name or "معرف شما"}


async def apply_code(session: AsyncSession, user: User, raw: str) -> Referral:
    """این عملیات دیگر کد را خارج از خرید ثبت نمی‌کند؛ فقط اعتبارسنجی می‌کند."""
    found = await validate_for_purchase(session, user, raw)
    if found is None:
        raise ReferralError("کد معرف را وارد کنید.")
    raise ReferralError("کد معرف فقط هنگام خرید قابل اعمال است؛ آن را در مرحله‌ی پرداخت وارد کنید.")


async def qualify_for_invoice(session: AsyncSession, invoice: Invoice) -> Referral | None:
    """پس از تأیید پرداخت: پاداش معرف (پلکانی) و خریدار (ثابت ۱۰۰٬۰۰۰) اتمیک پرداخت می‌شود."""
    if invoice.status != InvoiceStatus.APPROVED:
        return None
    code = _normalize(invoice.referral_code or "")
    if not code:
        return None
    user = await session.get(User, invoice.coach.user_id)
    if user is None:
        return None
    referrer = await find_coach_by_code(session, code)
    if referrer is None:
        return None
    if referrer.user_id == user.id or referrer.id == invoice.coach_id:
        return None   # خودمعرفی
    existing = await get_for_user(session, user.id)
    if existing is not None and existing.status in ("REWARDED", "REVERSED"):
        return None   # فقط یک بار برای هر کاربر
    if existing is not None and existing.first_invoice_id == invoice.id and existing.status == "REWARDED":
        return None
    # قفل ردیف معرف تا دو معرفی هم‌زمان یک سطح پاداش نگیرند
    await session.execute(select(Coach.id).where(Coach.id == referrer.id).with_for_update())
    prior = await qualified_count(session, referrer.id)
    coach_reward = reward_for(prior + 1)
    buyer_reward = BUYER_REWARD
    now = utcnow()
    if existing is not None:   # ردیف قدیمی PENDING: به این خرید متصل و واجد شرایط می‌شود
        res = await session.execute(
            update(Referral).where(Referral.id == existing.id, Referral.status == "PENDING")
            .values(status="REWARDED", referrer_coach_id=referrer.id, code=code,
                    first_invoice_id=invoice.id, reward_amount=coach_reward,
                    referred_reward=buyer_reward, qualified_at=now)
            .execution_options(synchronize_session=False)
        )
        if res.rowcount != 1:
            return None
        ref = await session.get(Referral, existing.id, populate_existing=True)
    else:
        try:
            async with session.begin_nested():
                ref = Referral(referrer_coach_id=referrer.id, referred_user_id=user.id, code=code,
                               status="REWARDED", first_invoice_id=invoice.id,
                               reward_amount=coach_reward, referred_reward=buyer_reward,
                               qualified_at=now)
                session.add(ref)
                await session.flush()
        except IntegrityError:
            return None
    # هر دو پاداش در همین تراکنش؛ خطا در هر کدام کل تراکنش را برمی‌گرداند
    await wallet.apply(session, referrer.id, coach_reward, "referral_reward",
                       ref=f"ref:{ref.id}:referrer", description=f"پاداش معرفی #{ref.id}",
                       referral_id=ref.id, invoice_id=invoice.id)
    await wallet.apply(session, invoice.coach_id, buyer_reward, "referral_reward",
                       ref=f"ref:{ref.id}:referred", description=f"پاداش کد معرف #{ref.id}",
                       referral_id=ref.id, invoice_id=invoice.id)
    await record_audit(session, action="referral.rewarded", actor_user_id=None,
                       target_type="referral", target_id=ref.id,
                       details={"referrer_coach_id": referrer.id,
                                "referred_coach_id": invoice.coach_id,
                                "coach_reward": coach_reward, "buyer_reward": buyer_reward,
                                "invoice_id": invoice.id})
    return ref


async def reverse_for_invoice(session: AsyncSession, invoice_id: int,
                              actor_user_id: int | None = None) -> Referral | None:
    """برگشت فاکتور واجدشرایط: پاداش هر دو طرف تا سقف موجودی پس گرفته می‌شود."""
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
    inv = await session.get(Invoice, invoice_id)
    coach_reward = int(ref.reward_amount or 0)
    buyer_reward = int(ref.referred_reward or BUYER_REWARD)
    if coach_reward > 0:
        await wallet.try_debit_capped(
            session, ref.referrer_coach_id, coach_reward, "referral_reversal",
            ref=f"refrev:{ref.id}:referrer", description=f"برگشت پاداش معرفی #{ref.id}",
            referral_id=ref.id, actor_user_id=actor_user_id)
    if buyer_reward > 0 and inv is not None:
        await wallet.try_debit_capped(
            session, inv.coach_id, buyer_reward, "referral_reversal",
            ref=f"refrev:{ref.id}:referred", description=f"برگشت پاداش کد معرف #{ref.id}",
            referral_id=ref.id, actor_user_id=actor_user_id)
    await record_audit(session, action="referral.reversed", actor_user_id=actor_user_id,
                       target_type="referral", target_id=ref.id,
                       details={"invoice_id": invoice_id, "coach_reward": coach_reward,
                                "buyer_reward": buyer_reward})
    return ref
