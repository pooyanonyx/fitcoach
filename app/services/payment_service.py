"""پرداخت دستی: فاکتور یک‌ساعته → رسید → تأیید/رد ادمین → فعال‌سازی اشتراک."""
from __future__ import annotations

import csv
import hashlib
import io
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.models import Coach, Invoice, InvoiceStatus, Plan, Role, Subscription, User
from app.security.audit import record_audit
from app.services import settings_service as cfg
from app.services.subscription_service import PLAN_DAYS, PLAN_LABEL, grant_days
from app.utils.dates import as_utc, fmt_date, utcnow

STATUS_LABEL = {
    InvoiceStatus.PENDING: "⏳ در انتظار پرداخت", InvoiceStatus.RECEIPT_SENT: "🧾 در انتظار تأیید",
    InvoiceStatus.APPROVED: "✅ تأیید شده", InvoiceStatus.REJECTED: "❌ رد شده",
    InvoiceStatus.EXPIRED: "⌛ منقضی شده", InvoiceStatus.CANCELLED: "🚫 لغو شده",
}


class PaymentError(Exception):
    pass


async def create_invoice(session: AsyncSession, settings: Settings, coach_id: int, plan: Plan) -> Invoice:
    if plan not in PLAN_DAYS:
        raise PaymentError("طرح نامعتبر است.")
    amount = await cfg.get_value(session, settings, "price_monthly" if plan == Plan.MONTHLY else "price_yearly")
    sim = await cfg.get_value(session, settings, "payment_simulation")
    card = await cfg.get_value(session, settings, "card_number")
    owner = await cfg.get_value(session, settings, "card_owner")
    if not sim and not card:
        raise PaymentError("اطلاعات کارت هنوز توسط ادمین تنظیم نشده است. با پشتیبانی تماس بگیرید.")
    if amount <= 0:
        raise PaymentError("قیمت این طرح هنوز تنظیم نشده است.")
    if (await session.execute(select(Invoice.id).where(
            Invoice.coach_id == coach_id, Invoice.status == InvoiceStatus.RECEIPT_SENT).limit(1))).first():
        raise PaymentError("رسید قبلی شما در انتظار بررسی است؛ تا اعلام نتیجه فاکتور جدید ساخته نمی‌شود.")
    # فاکتورهای باز قبلی (بدون رسید) لغو می‌شوند؛ فاکتور دارای رسید دست‌نخورده می‌ماند.
    await session.execute(
        update(Invoice).where(Invoice.coach_id == coach_id, Invoice.status == InvoiceStatus.PENDING)
        .values(status=InvoiceStatus.CANCELLED)
    )
    minutes = await cfg.get_value(session, settings, "invoice_minutes")
    inv = Invoice(coach_id=coach_id, plan=plan, amount=amount, card_number=card, card_owner=owner,
                  is_simulated=bool(sim), expires_at=utcnow() + timedelta(minutes=minutes))
    session.add(inv)
    await session.flush()
    return inv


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


async def approve(session: AsyncSession, invoice_id: int, admin_user_id: int) -> Subscription:
    """تأیید اتمی: فقط یک‌بار موفق می‌شود (UPDATE شرطی + قید یکتای subscriptions.invoice_id)."""
    pending = await session.get(Invoice, invoice_id)
    if pending is not None and pending.coach.user.role == Role.ATHLETE:   # پیش از هر تغییری
        raise PaymentError("این کاربر ورزشکار است و نمی‌تواند هم‌زمان مربی شود؛ فاکتور را رد کنید.")
    res = await session.execute(
        update(Invoice).where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.RECEIPT_SENT)
        .values(status=InvoiceStatus.APPROVED, reviewed_by_user_id=admin_user_id, reviewed_at=utcnow())
    )
    if res.rowcount != 1:
        raise PaymentError("این فاکتور قبلاً بررسی شده یا در انتظار تأیید نیست.")
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    user = inv.coach.user
    if user.role is None:       # خرید بدون کد: با تأیید پرداخت، حساب مربی فعال می‌شود
        user.role = Role.COACH
        await record_audit(session, action="coach.activated", actor_user_id=admin_user_id,
                           target_type="coach", target_id=inv.coach_id, details={"via": "purchase"})
    sub = await grant_days(session, inv.coach_id, PLAN_DAYS[inv.plan], inv.plan, invoice_id=inv.id)
    await record_audit(session, action="payment.approved", actor_user_id=admin_user_id,
                       target_type="invoice", target_id=inv.id,
                       details={"coach_id": inv.coach_id, "plan": inv.plan.value, "amount": inv.amount})
    return sub


async def reject(session: AsyncSession, invoice_id: int, admin_user_id: int, reason: str | None) -> Invoice:
    res = await session.execute(
        update(Invoice).where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.RECEIPT_SENT)
        .values(status=InvoiceStatus.REJECTED, reviewed_by_user_id=admin_user_id,
                reviewed_at=utcnow(), reject_reason=(reason or None))
    )
    if res.rowcount != 1:
        raise PaymentError("این فاکتور قبلاً بررسی شده یا در انتظار تأیید نیست.")
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
    await record_audit(session, action="payment.rejected", actor_user_id=admin_user_id,
                       target_type="invoice", target_id=inv.id, details={"reason": reason})
    return inv


async def expire_stale(session: AsyncSession) -> list[Invoice]:
    """فاکتورهای بدون رسید که مهلتشان گذشته؛ برای اطلاع‌رسانی برگردانده می‌شوند."""
    rows = (await session.execute(
        select(Invoice).where(Invoice.status == InvoiceStatus.PENDING, Invoice.expires_at <= utcnow())
    )).scalars().all()
    for inv in rows:
        inv.status = InvoiceStatus.EXPIRED
    await session.flush()
    return list(rows)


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
                "تاریخ صدور", "ارسال رسید", "تاریخ بررسی", "ادمین بررسی‌کننده", "دلیل رد", "آزمایشی"])
    reviewers = {u.id: u.full_name or u.telegram_id for u in (await session.execute(
        select(User).where(User.id.in_(select(Invoice.reviewed_by_user_id))))).scalars()}
    for i in (await session.execute(select(Invoice).order_by(Invoice.id))).scalars():
        u = i.coach.user
        w.writerow([safe(x) for x in (
            i.id, u.telegram_id, u.full_name, u.username, PLAN_LABEL[i.plan], i.amount, STATUS_LABEL[i.status],
            fmt_date(i.created_at, True), fmt_date(i.receipt_sent_at, True), fmt_date(i.reviewed_at, True),
            reviewers.get(i.reviewed_by_user_id), i.reject_reason, "بله" if i.is_simulated else "خیر")])
    return out.getvalue().encode("utf-8-sig")
