"""پرداخت دستی + کیف پول: فاکتور → کسر اختیاری از کیف پول → رسید باقی‌مانده → تأیید/رد ادمین → فعال‌سازی.

نکات مالی:
- کسر کیف پول فقط یک بار با ref یکتا («inv:<id>:wallet») انجام می‌شود.
- لغو/انقضا/رد/برگشت فاکتور، سهم کیف پول را با ref یکتا برمی‌گرداند.
- پرداخت کامل با کیف پول بدون نیاز به رسید فوراً تکمیل می‌شود.
- تأیید/فعال‌سازی با UPDATE شرطی و قید یکتای subscriptions.invoice_id از پردازش دوباره جلوگیری می‌کند.
"""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.locks import lock_coaches
from app.database.models import (
    Coach, Invoice, InvoiceStatus, Plan, Product, Referral, Role, Subscription, User,
)
from app.security.audit import record_audit
from app.services import (
    credit_service, discount_service, referral_service, settings_service as cfg, wallet_service as wallet,
)
from app.services.subscription_service import PLAN_DAYS, PLAN_LABEL, grant_days
from app.utils.dates import as_utc, fmt_date, utcnow

STATUS_LABEL = {
    InvoiceStatus.PENDING: "در انتظار پرداخت", InvoiceStatus.RECEIPT_SENT: "در انتظار تأیید",
    InvoiceStatus.APPROVED: "تأیید شده", InvoiceStatus.REJECTED: "رد شده",
    InvoiceStatus.EXPIRED: "منقضی شده", InvoiceStatus.CANCELLED: "لغو شده",
    InvoiceStatus.REFUNDED: "برگشت وجه",
}
# Official products. Prices are stored only in the products table.
DEFAULT_PACKAGES = (
    ("credits_5", 5, 100_000),
    ("credits_10", 10, 150_000),
    ("credits_15", 15, 180_000),
)
CANONICAL_PACKAGE_CODES = {c for c, _, _ in DEFAULT_PACKAGES}
DEFAULT_PACKAGE_CODE = "credits_5"
DEFAULT_PACKAGE_CREDITS = 5
DEFAULT_SUBSCRIPTIONS = (
    ("sub_monthly", Plan.MONTHLY, 300_000, "اشتراک ماهانه مربی"),
    ("sub_yearly", Plan.YEARLY, 3_000_000, "اشتراک سالانه مربی"),
)


class PaymentError(Exception):
    pass


# ---------------- محصولات (بسته‌های اعتبار) ----------------
async def ensure_default_products(session: AsyncSession) -> None:
    """Create base products once. Admin-created products are never overwritten."""
    for sort, (code, credits, default_price) in enumerate(DEFAULT_PACKAGES, 1):
        exists = (await session.execute(select(Product.id).where(Product.code == code))).first()
        if exists is None:
            session.add(Product(code=code, kind="credits",
                                 title=f"بسته {credits} اعتبار ساخت برنامه",
                                 credits=credits, price=default_price, active=True, sort=sort * 10))
    for sort, (code, plan, default_price, title) in enumerate(DEFAULT_SUBSCRIPTIONS, 1):
        exists = (await session.execute(select(Product.id).where(Product.code == code))).first()
        if exists is None:
            session.add(Product(code=code, kind="subscription", title=title, plan=plan,
                                 credits=15, price=default_price, active=True, sort=sort * 10))
    # فقط بسته‌های اعتباری قدیمیِ پیش‌فرض از فروش خارج می‌شوند؛ محصولات ساخته‌شده‌ی ادمین حفظ می‌شوند.
    await session.execute(
        update(Product).where(Product.kind == "credits", Product.code.like("credits_%"),
                              Product.code.not_in(CANONICAL_PACKAGE_CODES), Product.active.is_(True))
        .values(active=False).execution_options(synchronize_session=False)
    )
    await session.flush()


async def subscription_product(session: AsyncSession, plan: Plan,
                               *, active_only: bool = True) -> Product | None:
    """محصول اشتراک برای یک طرح؛ به‌طور پیش‌فرض فقط محصول فعال انتخاب می‌شود."""
    stmt = select(Product).where(Product.kind == "subscription", Product.plan == plan)
    if active_only:
        stmt = stmt.where(Product.active.is_(True))
    return (await session.execute(stmt.order_by(Product.sort, Product.id).limit(1))).scalars().first()


async def list_products(session: AsyncSession, *, kind: str | None = None,
                        active_only: bool = True) -> list[Product]:
    stmt = select(Product)
    if kind:
        stmt = stmt.where(Product.kind == kind)
    if active_only:
        stmt = stmt.where(Product.active.is_(True))
    return list((await session.execute(stmt.order_by(Product.sort, Product.id))).scalars().all())


def _clean_product_title(raw: str) -> str:
    title = " ".join(str(raw or "").split())[:120]
    if len(title) < 2:
        raise PaymentError("نام محصول خیلی کوتاه است.")
    return title


async def create_product(session: AsyncSession, *, title: str, credits: int = 0, price: int,
                         code: str | None = None, sort: int = 0, active: bool = True,
                         kind: str = "credits", plan: Plan | None = None) -> Product:
    if kind not in ("credits", "subscription"):
        raise PaymentError("نوع محصول نامعتبر است.")
    if kind == "subscription":
        if plan not in PLAN_DAYS:
            raise PaymentError("طرح محصول نامعتبر است.")
        c = int(credits)
        if c < 0 or c > 1000:
            raise PaymentError("تعداد اعتبار باید بین ۰ تا ۱۰۰۰ باشد.")
        credits = c
        code = (code or f"sub_{plan.value.lower()}_{utcnow():%Y%m%d%H%M%S%f}")[:32]
    else:
        plan = None
        if credits < 1 or credits > 1000:
            raise PaymentError("تعداد اعتبار باید بین ۱ تا ۱۰۰۰ باشد.")
        code = (code or f"pkg_{utcnow():%Y%m%d%H%M%S%f}")[:32]
    if price < 1 or price > 10**11:
        raise PaymentError("قیمت نامعتبر است.")
    if (await session.execute(select(Product.id).where(Product.code == code))).first():
        raise PaymentError("کد محصول تکراری است.")
    p = Product(code=code, kind=kind, plan=plan, title=_clean_product_title(title),
                credits=int(credits), price=int(price), active=active, sort=int(sort))
    session.add(p)
    await session.flush()
    return p


async def update_product(session: AsyncSession, product: Product, **fields) -> Product:
    if "title" in fields and fields["title"] is not None:
        product.title = _clean_product_title(fields["title"])
    if "credits" in fields and fields["credits"] is not None:
        c = int(fields["credits"])
        if product.kind == "credits":
            if not 1 <= c <= 1000:
                raise PaymentError("تعداد اعتبار باید بین ۱ تا ۱۰۰۰ باشد.")
        else:
            if c < 0 or c > 1000:
                raise PaymentError("تعداد اعتبار باید بین ۰ تا ۱۰۰۰ باشد.")
        product.credits = c
    if "price" in fields and fields["price"] is not None:
        v = int(fields["price"])
        if not 1 <= v <= 10**11:
            raise PaymentError("قیمت نامعتبر است.")
        product.price = v
    if "active" in fields and fields["active"] is not None:
        product.active = bool(fields["active"])
    if "sort" in fields and fields["sort"] is not None:
        product.sort = int(fields["sort"])
    await session.flush()
    return product


def invoice_label(inv: Invoice, product: Product | None = None) -> str:
    if product is not None:
        return product.title
    if inv.plan == Plan.CREDITS:
        return inv.product.title if inv.product_id and getattr(inv, "product", None) else "بسته اعتبار"
    return PLAN_LABEL.get(inv.plan, inv.plan.value)


# ---------------- فاکتور ----------------
async def _resolve_purchase(session: AsyncSession, settings: Settings, plan: Plan | None,
                            product_id: int | None) -> tuple[Plan, int, int, Product | None]:
    product = None
    if product_id is not None:
        product = await session.get(Product, product_id)
        if product is None or not product.active:
            raise PaymentError("این محصول در دسترس نیست.")
        if product.kind == "credits":
            plan = Plan.CREDITS
            credits = int(product.credits)
        else:
            plan = product.plan or plan
            credits = int(product.credits or 0)
        if plan not in PLAN_DAYS and plan != Plan.CREDITS:
            raise PaymentError("طرح محصول نامعتبر است.")
        price = int(product.price)
    else:
        if plan is None or plan not in PLAN_DAYS:
            raise PaymentError("طرح نامعتبر است.")
        product = await subscription_product(session, plan)
        if product is None:
            await ensure_default_products(session)
            product = await subscription_product(session, plan)
        if product is None:
            raise PaymentError("این طرح هنوز تنظیم نشده است.")
        price = int(product.price)
        credits = int(product.credits or 0)
    if price <= 0:
        raise PaymentError("قیمت این طرح هنوز تنظیم نشده است.")
    return plan, price, credits, product


async def _refund_wallet(session: AsyncSession, inv: Invoice, reason: str) -> None:
    if inv.wallet_used and inv.wallet_used > 0:
        await wallet.apply(session, inv.coach_id, int(inv.wallet_used), "refund",
                           ref=f"inv:{inv.id}:wallet_refund", description=reason[:300], invoice_id=inv.id)


async def _grant_purchase(session: AsyncSession, inv: Invoice, actor_user_id: int | None = None) -> Subscription | None:
    """اعطای مزایای خرید تأییدشده. فراخواننده باید status=APPROVED را اتمی ثبت کرده باشد."""
    user = inv.coach.user
    if user.role is None:       # خرید بدون کد: با تأیید پرداخت، حساب مربی فعال می‌شود
        user.role = Role.COACH
        await record_audit(session, action="coach.activated", actor_user_id=actor_user_id,
                           target_type="coach", target_id=inv.coach_id, details={"via": "purchase"})
    if inv.credits and inv.credits > 0:
        await credit_service.add(session, inv.coach_id, int(inv.credits), "pkg",
                                 ref=f"inv:{inv.id}:credits", actor=actor_user_id)
        await record_audit(session, action="credits.purchased", actor_user_id=actor_user_id,
                           target_type="invoice", target_id=inv.id,
                           details={"credits": inv.credits, "coach_id": inv.coach_id})
        return None
    if inv.plan in PLAN_DAYS:
        return await grant_days(session, inv.coach_id, PLAN_DAYS[inv.plan], inv.plan, invoice_id=inv.id)
    raise PaymentError("طرح این فاکتور نامعتبر است.")


async def quote(session: AsyncSession, settings: Settings, coach_id: int, plan: Plan | None = None,
                *, product_id: int | None = None, use_wallet: bool = True,
                discount_code: str | None = None, referral_code: str | None = None,
                use_saved_referral: bool = True) -> dict:
    """محاسبه‌ی کامل قیمت بدون ساخت فاکتور: قیمت اصلی، تخفیف، کیف پول، قابل پرداخت و مزیت معرف."""
    plan, price, credits, product = await _resolve_purchase(session, settings, plan, product_id)
    kind = "credits" if plan == Plan.CREDITS else "subscription"
    dc, discount_amount, discount_norm = None, 0, None
    if discount_code and str(discount_code).strip():
        try:
            dc, discount_amount = await discount_service.validate(
                session, str(discount_code), product_kind=kind, price=price)
        except discount_service.DiscountError as exc:
            raise PaymentError(str(exc))
        discount_norm = dc.code
    coach = await session.get(Coach, coach_id)
    if coach is None:
        raise PaymentError("حساب مربی پیدا نشد.")
    user = await session.get(User, coach.user_id)
    if user is None:
        raise PaymentError("حساب کاربری پیدا نشد.")
    explicit_ref = bool(referral_code and str(referral_code).strip())
    if not explicit_ref and use_saved_referral:
        referral_code = getattr(user, "active_referral_code", None)
    ref_preview, ref_norm = None, None
    if referral_code and str(referral_code).strip():
        try:
            ref_preview = await referral_service.preview(session, user, str(referral_code))
        except referral_service.ReferralError as exc:
            if not explicit_ref:
                referral_code = None
            else:
                raise PaymentError(str(exc))
        if referral_code and str(referral_code).strip() and ref_preview is None:
            raise PaymentError("کد معرف معتبر نیست.")
        if ref_preview is not None:
            ref_norm = ref_preview["code"]
    after_discount = max(0, price - discount_amount)
    # Open invoices are replaced by the next one and give their wallet share back, so count it.
    held = (await session.execute(select(func.coalesce(func.sum(Invoice.wallet_used), 0)).where(
        Invoice.coach_id == coach_id, Invoice.status == InvoiceStatus.PENDING))).scalar_one()
    bal = await wallet.balance(session, coach_id) + int(held)
    wallet_used = min(bal, after_discount) if use_wallet and bal > 0 else 0
    payable = max(0, after_discount - wallet_used)
    return {"plan": plan, "product": product, "price": price, "credits": credits,
            "product_kind": kind, "discount": dc, "discount_amount": discount_amount,
            "discount_code": discount_norm, "referral": ref_preview, "referral_code": ref_norm,
            "referral_reward": referral_service.BUYER_REWARD if ref_preview else 0,
            "wallet_balance": bal, "wallet_used": wallet_used, "payable": payable}


async def _lock_purchase(session: AsyncSession, coach_id: int, referral_code: str | None) -> None:
    """Lock the buyer and (if any) the referrer together, in one fixed order."""
    if not referral_code:
        referral_code = (await session.execute(
            select(User.active_referral_code).join(Coach, Coach.user_id == User.id).where(Coach.id == coach_id)
        )).scalar_one_or_none()
    referrer = await referral_service.find_coach_by_code(session, referral_code) if referral_code else None
    await lock_coaches(session, coach_id, *([referrer.id] if referrer else []))


async def create_invoice(session: AsyncSession, settings: Settings, coach_id: int, plan: Plan | None = None,
                         *, product_id: int | None = None, use_wallet: bool = True,
                         discount_code: str | None = None, referral_code: str | None = None,
                         use_saved_referral: bool = True) -> Invoice:
    # Lock before pricing: parallel requests must not leave two open invoices or price with a stale wallet.
    await _lock_purchase(session, coach_id, referral_code)
    try:
        q = await quote(session, settings, coach_id, plan, product_id=product_id, use_wallet=use_wallet,
                        discount_code=discount_code, referral_code=referral_code,
                        use_saved_referral=use_saved_referral)
    except discount_service.DiscountError as exc:
        raise PaymentError(str(exc))
    plan, price, credits, product = q["plan"], q["price"], q["credits"], q["product"]
    discount_amount, wallet_used, payable = q["discount_amount"], q["wallet_used"], q["payable"]
    dc = q["discount"]
    # یک رسید در انتظار بررسی: فاکتور جدید ساخته نمی‌شود
    if (await session.execute(select(Invoice.id).where(
            Invoice.coach_id == coach_id, Invoice.status == InvoiceStatus.RECEIPT_SENT).limit(1))).first():
        raise PaymentError("رسید قبلی شما در انتظار بررسی است؛ تا اعلام نتیجه فاکتور جدید ساخته نمی‌شود.")
    sim = bool(settings.payment_simulation)
    card = await cfg.get_value(session, "card_number")
    owner = await cfg.get_value(session, "card_owner")
    if payable > 0 and not sim and not card:
        raise PaymentError("اطلاعات کارت هنوز توسط ادمین تنظیم نشده است. با پشتیبانی تماس بگیرید.")
    # فاکتورهای باز قبلی (بدون رسید) لغو و سهم کیف پولشان برمی‌گردد؛ فاکتور دارای رسید دست‌نخورده می‌ماند.
    for old in (await session.execute(
            select(Invoice).where(Invoice.coach_id == coach_id, Invoice.status == InvoiceStatus.PENDING)
    )).scalars().all():
        if not await _close_pending(session, old, InvoiceStatus.CANCELLED):
            continue
        await _refund_wallet(session, old, f"لغو فاکتور #{old.id} به‌خاطر فاکتور جدید")
    minutes = int(await cfg.get_value(session, "invoice_minutes"))
    coach = await session.get(Coach, coach_id)
    if coach is None:
        raise PaymentError("حساب مربی پیدا نشد.")
    user = await session.get(User, coach.user_id)
    if q.get("referral_code") and user is not None:
        try:
            await referral_service.save_active_code(session, user, q["referral_code"])
        except referral_service.ReferralError:
            pass
    inv = Invoice(coach_id=coach_id, plan=plan, amount=payable, original_amount=price, wallet_used=0,
                  product_id=product.id if product else None, credits=credits,
                  discount_code_id=dc.id if dc else None, discount_amount=discount_amount,
                  referral_code=q["referral_code"],
                  card_number=card, card_owner=owner, is_simulated=bool(sim),
                  expires_at=utcnow() + timedelta(minutes=minutes), coach=coach, product=product)
    session.add(inv)
    await session.flush()
    if payable == 0:   # پرداخت کامل با کیف پول؛ بدون نیاز به رسید
        if inv.discount_code_id:
            try:
                await discount_service.redeem_for_invoice(session, inv)
            except discount_service.DiscountError as exc:
                raise PaymentError(str(exc))
        if wallet_used > 0:
            await wallet.apply(session, coach_id, -wallet_used, "purchase", ref=f"inv:{inv.id}:wallet",
                               description=f"پرداخت از کیف پول برای فاکتور #{inv.id}", invoice_id=inv.id)
            inv.wallet_used = wallet_used
        inv.status = InvoiceStatus.APPROVED
        inv.reviewed_at = utcnow()
        await session.flush()
        await _grant_purchase(session, inv)
        await record_audit(session, action="payment.approved", actor_user_id=None,
                           target_type="invoice", target_id=inv.id,
                           details={"coach_id": inv.coach_id, "plan": inv.plan.value,
                                    "amount": inv.amount, "via": "wallet"})
        await referral_service.qualify_for_invoice(session, inv)
    elif wallet_used > 0:
        await wallet.apply(session, coach_id, -wallet_used, "purchase", ref=f"inv:{inv.id}:wallet",
                           description=f"پرداخت از کیف پول برای فاکتور #{inv.id}", invoice_id=inv.id)
        inv.wallet_used = wallet_used
        await session.flush()
    return inv


async def _close_pending(session: AsyncSession, inv: Invoice, status: InvoiceStatus) -> bool:
    """PENDING → status, only if a receipt was not submitted in the meantime."""
    res = await session.execute(update(Invoice).where(
        Invoice.id == inv.id, Invoice.status == InvoiceStatus.PENDING)
        .values(status=status).execution_options(synchronize_session=False))
    if res.rowcount != 1:
        return False
    await session.refresh(inv, ["status"])
    return True


def is_expired(inv: Invoice) -> bool:
    return as_utc(inv.expires_at) <= utcnow()


async def get_open_invoice(session: AsyncSession, coach_id: int, invoice_id: int) -> Invoice | None:
    inv = await session.get(Invoice, invoice_id)
    if inv is None or inv.coach_id != coach_id:
        return None
    return inv


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def find_duplicate(session: AsyncSession, receipt_hash: str, exclude_id: int) -> Invoice | None:
    return (await session.execute(
        select(Invoice).where(
            Invoice.receipt_hash == receipt_hash, Invoice.id != exclude_id,
            Invoice.status.in_([InvoiceStatus.RECEIPT_SENT, InvoiceStatus.APPROVED]),
        ).limit(1)
    )).scalar_one_or_none()


async def submit_receipt(session: AsyncSession, inv: Invoice, *, file_id: str | None,
                         path: str | None, file_hash: str | None, text: str | None = None) -> None:
    """PENDING → RECEIPT_SENT به‌صورت اتمی و فقط پیش از انقضای فاکتور."""
    res = await session.execute(
        update(Invoice).where(
            Invoice.id == inv.id, Invoice.status == InvoiceStatus.PENDING, Invoice.expires_at > utcnow()
        ).values(status=InvoiceStatus.RECEIPT_SENT, receipt_file_id=file_id, receipt_path=path,
                 receipt_hash=file_hash, receipt_sent_at=utcnow(), receipt_text=text)
        # مقایسه‌ی تاریخ فقط در دیتابیس انجام شود؛ SQLite زمان بدون منطقه برمی‌گرداند و
        # ارزیابی داخل پایتون خطای naive/aware می‌داد.
        .execution_options(synchronize_session=False)
    )
    if res.rowcount != 1:
        raise PaymentError("مهلت این فاکتور تمام شده یا رسید قبلاً ثبت شده است.")
    await session.refresh(inv)


async def approve(session: AsyncSession, invoice_id: int, admin_user_id: int) -> Subscription | None:
    """تأیید اتمی: فقط یک‌بار موفق می‌شود (UPDATE شرطی + قید یکتای subscriptions.invoice_id)."""
    pending = await session.get(Invoice, invoice_id)
    if pending is not None and pending.coach.user.role == Role.ATHLETE:   # پیش از هر تغییری
        raise PaymentError("این کاربر ورزشکار است و نمی‌تواند هم‌زمان مربی شود؛ فاکتور را رد کنید.")
    if pending is not None:
        await _lock_purchase(session, pending.coach_id, pending.referral_code)
    res = await session.execute(
        update(Invoice).where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.RECEIPT_SENT)
        .values(status=InvoiceStatus.APPROVED, reviewed_by_user_id=admin_user_id, reviewed_at=utcnow())
    )
    if res.rowcount != 1:
        raise PaymentError("این فاکتور قبلاً بررسی شده یا در انتظار تأیید نیست.")
    inv = await session.get(Invoice, invoice_id, populate_existing=True)
    if inv.discount_code_id:
        try:
            await discount_service.redeem_for_invoice(session, inv)
        except discount_service.DiscountError as exc:
            raise PaymentError(str(exc))
    sub = await _grant_purchase(session, inv, actor_user_id=admin_user_id)
    await record_audit(session, action="payment.approved", actor_user_id=admin_user_id,
                       target_type="invoice", target_id=inv.id,
                       details={"coach_id": inv.coach_id, "plan": inv.plan.value, "amount": inv.amount,
                                "credits": inv.credits})
    from app.services import activity_service
    await activity_service.record(session, actor_user_id=admin_user_id, target_coach_id=inv.coach_id,
                                 event_type="payment.approved", entity_type="invoice",
                                 entity_id=str(inv.id), summary=f"پرداخت فاکتور #{inv.id} تأیید شد",
                                 new_value={"plan": inv.plan.value, "amount": inv.amount, "credits": inv.credits})
    await referral_service.qualify_for_invoice(session, inv)
    return sub


async def reject(session: AsyncSession, invoice_id: int, admin_user_id: int, reason: str | None) -> Invoice:
    res = await session.execute(
        update(Invoice).where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.RECEIPT_SENT)
        .values(status=InvoiceStatus.REJECTED, reviewed_by_user_id=admin_user_id,
                reviewed_at=utcnow(), reject_reason=(reason or None))
    )
    if res.rowcount != 1:
        raise PaymentError("این فاکتور قبلاً بررسی شده یا در انتظار تأیید نیست.")
    inv = await session.get(Invoice, invoice_id, populate_existing=True)
    await _refund_wallet(session, inv, f"برگشت کیف پول برای فاکتور ردشده #{inv.id}")
    await record_audit(session, action="payment.rejected", actor_user_id=admin_user_id,
                       target_type="invoice", target_id=inv.id, details={"reason": reason})
    return inv


async def cancel(session: AsyncSession, invoice_id: int, coach_id: int | None = None,
                 admin_user_id: int | None = None) -> Invoice:
    stmt = update(Invoice).where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.PENDING)
    if coach_id is not None:
        stmt = stmt.where(Invoice.coach_id == coach_id)
    res = await session.execute(stmt.values(status=InvoiceStatus.CANCELLED))
    if res.rowcount != 1:
        raise PaymentError("این فاکتور دیگر قابل لغو نیست.")
    inv = await session.get(Invoice, invoice_id, populate_existing=True)
    await _refund_wallet(session, inv, f"لغو فاکتور #{inv.id}")
    await record_audit(session, action="payment.cancelled", actor_user_id=admin_user_id,
                       target_type="invoice", target_id=inv.id)
    return inv


async def reverse_invoice(session: AsyncSession, invoice_id: int, admin_user_id: int,
                          reason: str | None = None) -> Invoice:
    """برگشت وجه فاکتور تأییدشده: مزایا و پاداش معرفی به‌صورت سازگار پس گرفته می‌شوند."""
    # Same lock order as purchases (coaches first, then wallet/invoice rows), otherwise the two can deadlock.
    buyer_id = (await session.execute(select(Invoice.coach_id).where(Invoice.id == invoice_id))).scalar_one_or_none()
    if buyer_id is not None:
        referrers = (await session.execute(
            select(Referral.referrer_coach_id).where(Referral.first_invoice_id == invoice_id))).scalars().all()
        await lock_coaches(session, buyer_id, *referrers)
    res = await session.execute(
        update(Invoice).where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.APPROVED)
        .values(status=InvoiceStatus.REFUNDED, reject_reason=(reason or None)[:300] if reason else None)
    )
    if res.rowcount != 1:
        raise PaymentError("فقط فاکتور تأییدشده قابل برگشت است.")
    inv = await session.get(Invoice, invoice_id, populate_existing=True)
    await _refund_wallet(session, inv, f"برگشت کیف پول فاکتور #{inv.id}")
    await discount_service.release_for_invoice(session, inv.id, actor_user_id=admin_user_id)
    if inv.credits and inv.credits > 0:
        have = await credit_service.balance(session, inv.coach_id)
        deduct = min(have, int(inv.credits))
        if deduct > 0:
            await credit_service.add(session, inv.coach_id, -deduct, "admin",
                                     ref=f"inv:{inv.id}:revoke_credits", actor=admin_user_id)
    else:
        sub = (await session.execute(
            select(Subscription).where(Subscription.invoice_id == inv.id)
        )).scalar_one_or_none()
        days = PLAN_DAYS.get(inv.plan)
        if sub is not None and days:
            await _reduce_subscription(session, inv.coach_id, days)
        have = await credit_service.balance(session, inv.coach_id)
        revoke_amount = int(inv.credits or 0)
        if revoke_amount <= 0:
            prod = getattr(inv, "product", None)
            if prod is not None:
                revoke_amount = int(prod.credits or 0)
            else:
                revoke_amount = credit_service.PER_SUBSCRIPTION
        deduct = min(have, revoke_amount) if revoke_amount > 0 else 0
        if deduct > 0:
            await credit_service.add(session, inv.coach_id, -deduct, "admin",
                                     ref=f"inv:{inv.id}:revoke_credits", actor=admin_user_id)
    await referral_service.reverse_for_invoice(session, inv.id, admin_user_id)
    await record_audit(session, action="payment.reversed", actor_user_id=admin_user_id,
                       target_type="invoice", target_id=inv.id,
                       details={"reason": reason, "amount": inv.amount})
    return inv


async def _reduce_subscription(session: AsyncSession, coach_id: int, days: int) -> None:
    from app.services import subscription_service as subs
    await subs.reduce_time(session, coach_id, days)


async def expire_stale(session: AsyncSession) -> list[Invoice]:
    """فاکتورهای بدون رسید که مهلتشان گذشته؛ برای اطلاع‌رسانی برگردانده می‌شوند."""
    rows = (await session.execute(
        select(Invoice).where(Invoice.status == InvoiceStatus.PENDING, Invoice.expires_at <= utcnow())
    )).scalars().all()
    closed = []
    for inv in rows:
        if await _close_pending(session, inv, InvoiceStatus.EXPIRED):
            await _refund_wallet(session, inv, f"انقضای فاکتور #{inv.id}")
            closed.append(inv)
    await session.flush()
    return closed


async def coach_for_purchase(session: AsyncSession, user_id: int) -> Coach:
    """ردیف مربی برای صدور فاکتور. نقش تا تأیید پرداخت خالی می‌ماند و هیچ دسترسی‌ای نمی‌دهد."""
    coach = (await session.execute(select(Coach).where(Coach.user_id == user_id))).scalar_one_or_none()
    if coach is None:
        coach = Coach(user_id=user_id)
        session.add(coach)
        await session.flush()
    return coach


async def export_csv(session: AsyncSession) -> bytes:
    """همه‌ی فاکتورها؛ utf-8-sig تا اکسل فارسی را درست نشان دهد."""
    def safe(v):
        v = "" if v is None else str(v)
        return "'" + v if v.startswith(("=", "+", "-", "@")) else v

    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["شماره فاکتور", "آیدی تلگرام", "نام", "نام کاربری", "طرح", "مبلغ (تومان)", "وضعیت",
                "تاریخ صدور", "ارسال رسید", "تاریخ بررسی", "ادمین بررسی‌کننده", "دلیل رد", "آزمایشی",
                "کیف پول مصرف‌شده", "اعتبار بسته", "تخفیف", "کد تخفیف", "کد معرف"])
    reviewers = {u.id: u.full_name or u.telegram_id for u in (await session.execute(
        select(User).where(User.id.in_(select(Invoice.reviewed_by_user_id))))).scalars()}
    for i in (await session.execute(select(Invoice).order_by(Invoice.id))).scalars():
        u = i.coach.user
        w.writerow([safe(x) for x in (
            i.id, u.telegram_id, u.full_name, u.username, PLAN_LABEL.get(i.plan, i.plan.value),
            i.amount, STATUS_LABEL[i.status],
            fmt_date(i.created_at, True), fmt_date(i.receipt_sent_at, True), fmt_date(i.reviewed_at, True),
            reviewers.get(i.reviewed_by_user_id), i.reject_reason, "بله" if i.is_simulated else "خیر",
            i.wallet_used or 0, i.credits or 0, i.discount_amount or 0, i.discount_code_id or "",
            i.referral_code or "")])
    return out.getvalue().encode("utf-8-sig")
