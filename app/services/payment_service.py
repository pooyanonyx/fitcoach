"""پرداخت دستی: فاکتور یک‌ساعته → رسید → تأیید/رد ادمین → فعال‌سازی اشتراک."""
from __future__ import annotations

import hashlib
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.models import Invoice, InvoiceStatus, Plan, Subscription
from app.security.audit import record_audit
from app.services import settings_service as cfg
from app.services.subscription_service import PLAN_DAYS, grant_days
from app.utils.dates import as_utc, utcnow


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
                         path: str | None, file_hash: str | None) -> None:
    """PENDING → RECEIPT_SENT به‌صورت اتمی و فقط پیش از انقضای فاکتور."""
    res = await session.execute(
        update(Invoice).where(
            Invoice.id == inv.id, Invoice.status == InvoiceStatus.PENDING, Invoice.expires_at > utcnow()
        ).values(status=InvoiceStatus.RECEIPT_SENT, receipt_file_id=file_id, receipt_path=path,
                 receipt_hash=file_hash, receipt_sent_at=utcnow())
    )
    if res.rowcount != 1:
        raise PaymentError("مهلت این فاکتور تمام شده یا رسید قبلاً ثبت شده است.")
    await session.refresh(inv)


async def approve(session: AsyncSession, invoice_id: int, admin_user_id: int) -> Subscription:
    """تأیید اتمی: فقط یک‌بار موفق می‌شود (UPDATE شرطی + قید یکتای subscriptions.invoice_id)."""
    res = await session.execute(
        update(Invoice).where(Invoice.id == invoice_id, Invoice.status == InvoiceStatus.RECEIPT_SENT)
        .values(status=InvoiceStatus.APPROVED, reviewed_by_user_id=admin_user_id, reviewed_at=utcnow())
    )
    if res.rowcount != 1:
        raise PaymentError("این فاکتور قبلاً بررسی شده یا در انتظار تأیید نیست.")
    inv = await session.get(Invoice, invoice_id)
    await session.refresh(inv)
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
