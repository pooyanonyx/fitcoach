"""کد تخفیف: درصدی یا مبلغ ثابت؛ اعتبارسنجی سرور، مصرف اتمی فقط پس از تأیید پرداخت.

مصرف کد فقط هنگام تأیید فاکتور (پرداخت موفق) ثبت می‌شود؛ فاکتور در انتظار/ردشده سقف مصرف را کم نمی‌کند.
افزایش used_count با UPDATE شرطی است تا خریدهای هم‌زمان از سقف عبور نکنند.
"""
from __future__ import annotations

import re
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, DiscountCode, DiscountRedemption, Invoice
from app.security.audit import record_audit
from app.utils.dates import as_utc, utcnow

KINDS = {"percent": "درصدی", "fixed": "مبلغ ثابت"}
APPLIES = {None: "همه‌ی محصولات", "all": "همه‌ی محصولات", "credits": "بسته‌های اعتبار",
           "subscription": "اشتراک ماهانه/سالانه"}
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{3,24}$")


class DiscountError(Exception):
    pass


def normalize(raw: str | None) -> str:
    return "".join((raw or "").upper().split())


def clean_code(raw: str) -> str:
    code = normalize(raw)
    if not CODE_RE.match(code):
        raise DiscountError("کد تخفیف باید ۳ تا ۲۴ نویسه‌ی انگلیسی/عدد باشد.")
    return code


def _clean_applies(raw: str | None) -> str | None:
    val = (raw or "").strip().lower()
    if val in ("", "all", "none"):
        return None
    if val not in ("credits", "subscription"):
        raise DiscountError("محصول مجاز کد تخفیف نامعتبر است.")
    return val


def _clean_value(kind: str, value: int) -> int:
    if kind not in KINDS:
        raise DiscountError("نوع تخفیف نامعتبر است.")
    v = int(value)
    if kind == "percent":
        if not 1 <= v <= 100:
            raise DiscountError("درصد تخفیف باید بین ۱ تا ۱۰۰ باشد.")
    else:
        if not 1 <= v <= 10**11:
            raise DiscountError("مبلغ تخفیف نامعتبر است.")
    return v


async def get_by_id(session: AsyncSession, discount_id: int) -> DiscountCode | None:
    return await session.get(DiscountCode, discount_id)


async def get_by_code(session: AsyncSession, raw: str | None) -> DiscountCode | None:
    code = normalize(raw)
    if not code:
        return None
    return (await session.execute(
        select(DiscountCode).where(DiscountCode.code == code)
    )).scalar_one_or_none()


async def create_code(session: AsyncSession, *, code: str, kind: str, value: int, max_uses: int = 0,
                      expires_at: datetime | None = None, applies_to: str | None = None,
                      active: bool = True, created_by_user_id: int | None = None) -> DiscountCode:
    code = clean_code(code)
    kind = (kind or "percent").strip().lower()
    v = _clean_value(kind, value)
    uses = int(max_uses or 0)
    if uses < 0 or uses > 10**7:
        raise DiscountError("سقف استفاده نامعتبر است (۰ = نامحدود).")
    if await get_by_code(session, code) is not None:
        raise DiscountError("این کد تخفیف قبلاً ثبت شده است.")
    dc = DiscountCode(code=code, kind=kind, value=v, max_uses=uses, used_count=0,
                      applies_to=_clean_applies(applies_to), active=bool(active),
                      expires_at=expires_at, created_by_user_id=created_by_user_id)
    session.add(dc)
    try:
        await session.flush()
    except IntegrityError:   # ادمین دیگری هم‌زمان همین کد را ساخت
        await session.rollback()
        raise DiscountError("این کد تخفیف قبلاً ثبت شده است.") from None
    await record_audit(session, action="discount.created", actor_user_id=created_by_user_id,
                       target_type="discount", target_id=dc.id,
                       details={"code": dc.code, "kind": dc.kind, "value": dc.value,
                                "max_uses": dc.max_uses, "applies_to": dc.applies_to})
    return dc


async def update_code(session: AsyncSession, dc: DiscountCode, *, value: int | None = None,
                      max_uses: int | None = None, expires_at: datetime | None | str = "keep",
                      applies_to: str | None | str = "keep", active: bool | None = None,
                      actor_user_id: int | None = None) -> DiscountCode:
    if value is not None:
        dc.value = _clean_value(dc.kind, value)
    if max_uses is not None:
        uses = int(max_uses)
        if uses < 0 or uses > 10**7:
            raise DiscountError("سقف استفاده نامعتبر است.")
        dc.max_uses = uses
    if expires_at != "keep":
        dc.expires_at = expires_at
    if applies_to != "keep":
        dc.applies_to = _clean_applies(applies_to)
    if active is not None:
        dc.active = bool(active)
    await session.flush()
    await record_audit(session, action="discount.updated", actor_user_id=actor_user_id,
                       target_type="discount", target_id=dc.id,
                       details={"active": dc.active, "value": dc.value, "max_uses": dc.max_uses})
    return dc


async def list_codes(session: AsyncSession, *, active_only: bool = False) -> list[DiscountCode]:
    stmt = select(DiscountCode).order_by(DiscountCode.id.desc())
    if active_only:
        stmt = stmt.where(DiscountCode.active.is_(True))
    return list((await session.execute(stmt)).scalars().all())


def compute_amount(dc: DiscountCode, price: int) -> int:
    if dc.kind == "percent":
        return min(price, max(0, price * int(dc.value) // 100))
    return min(price, max(0, int(dc.value)))


async def validate(session: AsyncSession, raw: str | None, *, product_kind: str, price: int,
                   now: datetime | None = None) -> tuple[DiscountCode, int]:
    dc = await get_by_code(session, raw)
    if dc is None:
        raise DiscountError("کد تخفیف معتبر نیست.")
    if not dc.active:
        raise DiscountError("این کد تخفیف غیرفعال است.")
    now = now or utcnow()
    if dc.expires_at is not None and as_utc(dc.expires_at) <= now:
        raise DiscountError("مهلت این کد تخفیف تمام شده است.")
    if dc.max_uses and dc.used_count >= dc.max_uses:
        raise DiscountError("ظرفیت استفاده‌ی این کد تخفیف تمام شده است.")
    if dc.applies_to and dc.applies_to != "all" and dc.applies_to != product_kind:
        raise DiscountError("این کد تخفیف برای این محصول قابل استفاده نیست.")
    amount = compute_amount(dc, int(price))
    if amount <= 0:
        raise DiscountError("این کد برای این محصول تخفیفی ایجاد نمی‌کند.")
    return dc, amount


async def redeem_for_invoice(session: AsyncSession, inv: Invoice) -> DiscountRedemption | None:
    """مصرف اتمی کد هنگام تأیید پرداخت. اگر ظرفیت تمام شده باشد خطا می‌دهد (تراکنش برمی‌گردد)."""
    if not inv.discount_code_id or not inv.discount_amount:
        return None
    existing = (await session.execute(
        select(DiscountRedemption).where(DiscountRedemption.invoice_id == inv.id)
    )).scalar_one_or_none()
    if existing is not None:
        return existing
    stmt = update(DiscountCode).where(DiscountCode.id == inv.discount_code_id)
    stmt = stmt.where((DiscountCode.max_uses == 0) |
                      (DiscountCode.used_count < DiscountCode.max_uses))
    stmt = stmt.values(used_count=DiscountCode.used_count + 1)
    try:
        async with session.begin_nested():
            res = await session.execute(stmt.execution_options(synchronize_session=False))
            if res.rowcount != 1:
                raise DiscountError("ظرفیت استفاده‌ی این کد تخفیف تمام شده است؛ فاکتور را رد کنید.")
            red = DiscountRedemption(discount_id=inv.discount_code_id, invoice_id=inv.id,
                                     coach_id=inv.coach_id, amount=int(inv.discount_amount))
            session.add(red)
            await session.flush()
    except IntegrityError:
        red = (await session.execute(
            select(DiscountRedemption).where(DiscountRedemption.invoice_id == inv.id)
        )).scalar_one_or_none()
        return red
    return red


async def release_for_invoice(session: AsyncSession, invoice_id: int,
                              actor_user_id: int | None = None) -> DiscountRedemption | None:
    """برگشت فاکتور تأییدشده: مصرف کد آزاد و شمارنده‌ی استفاده کم می‌شود."""
    red = (await session.execute(
        select(DiscountRedemption).where(DiscountRedemption.invoice_id == invoice_id)
    )).scalar_one_or_none()
    if red is None:
        return None
    await session.delete(red)
    await session.execute(
        update(DiscountCode).where(DiscountCode.id == red.discount_id, DiscountCode.used_count > 0)
        .values(used_count=DiscountCode.used_count - 1).execution_options(synchronize_session=False)
    )
    await session.flush()
    await record_audit(session, action="discount.released", actor_user_id=actor_user_id,
                       target_type="invoice", target_id=invoice_id,
                       details={"discount_id": red.discount_id, "amount": red.amount})
    return red


async def redemptions(session: AsyncSession, discount_id: int, limit: int = 50) -> list[DiscountRedemption]:
    return list((await session.execute(
        select(DiscountRedemption).where(DiscountRedemption.discount_id == discount_id)
        .order_by(DiscountRedemption.id.desc()).limit(limit)
    )).scalars().all())


async def stats(session: AsyncSession, dc: DiscountCode) -> dict:
    rows = await redemptions(session, dc.id, limit=1000)
    return {"redemptions": len(rows), "used_count": dc.used_count, "max_uses": dc.max_uses,
            "total_discount": sum(int(r.amount) for r in rows),
            "remaining": None if not dc.max_uses else max(0, dc.max_uses - dc.used_count)}


def describe(dc: DiscountCode) -> str:
    val = f"{dc.value}٪" if dc.kind == "percent" else f"{dc.value:,} تومان"
    return val


async def list_names(session: AsyncSession, ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    rows = (await session.execute(select(Coach.id, Coach.display_name).where(Coach.id.in_(ids)))).all()
    return {cid: name for cid, name in rows}
