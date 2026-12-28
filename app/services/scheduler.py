"""کارهای پس‌زمینه: انقضای فاکتور، یادآوری پایان اشتراک، پاکسازی رسیدهای قدیمی."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from aiogram import Bot
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.database.models import Coach, Invoice, InvoiceStatus, Subscription
from app.services import cleanup_service
from app.services import payment_service, settings_service as cfg
from app.services.notification_service import safe_send
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, fmt_date, utcnow

log = logging.getLogger(__name__)
INTERVAL = 60


_last_orphan_scan = None


async def _expire_invoices(bot, session, settings, storage, now) -> None:
    expired = await payment_service.expire_stale(session)
    await session.commit()
    for inv in expired:
        await safe_send(bot, inv.coach.user.telegram_id,
                        f"⌛ مهلت پرداخت فاکتور #{inv.id} تمام شد. برای ادامه فاکتور جدید بسازید.")


async def _purge_plans(bot, session, settings, storage, now) -> None:
    await cleanup_service.purge_plans(session, now)


async def _purge_demos(bot, session, settings, storage, now) -> None:
    await cleanup_service.reconcile_demos(session, now)
    for _coach_id, demo_tg in await cleanup_service.purge_expired_demos(session, storage, now):
        await safe_send(bot, demo_tg,
                        "⏰ دوره‌ی آزمایشی ۳ روزه‌ی شما به پایان رسید و داده‌های آزمایشی (برنامه‌ها، ورزشکاران و "
                        "فایل‌های شما) پاک شد. برای ادامه‌ی استفاده از FitCoach اشتراک مربی تهیه کنید.")


async def _purge_orphans(bot, session, settings, storage, now) -> None:
    global _last_orphan_scan
    if _last_orphan_scan is None or now - _last_orphan_scan > timedelta(hours=6):
        _last_orphan_scan = now
        await cleanup_service.purge_orphans(session, storage, now)


async def _deliver(bot, session, outbox: list[tuple[int, str]]) -> None:
    """Commit the "already reminded" flags first: a failed commit must not repeat messages every minute."""
    await session.commit()
    for chat_id, text in outbox:
        await safe_send(bot, chat_id, text)


async def _invoice_reminders(bot, session, settings, storage, now) -> None:
    outbox: list[tuple[int, str]] = []
    for inv in (await session.execute(select(Invoice).where(
            Invoice.status == InvoiceStatus.PENDING, Invoice.expiry_reminded.is_(False),
            Invoice.expires_at <= now + timedelta(minutes=10), Invoice.expires_at > now))).scalars().all():
        inv.expiry_reminded = True
        outbox.append((inv.coach.user.telegram_id,
                       f"⏰ کمتر از ۱۰ دقیقه تا پایان مهلت فاکتور #{inv.id} مانده است. "
                        "اگر واریز کرده‌اید رسید را بفرستید."))
    for inv in (await session.execute(select(Invoice).where(
            Invoice.status == InvoiceStatus.RECEIPT_SENT, Invoice.admin_reminded.is_(False),
            Invoice.receipt_sent_at <= now - timedelta(minutes=30)))).scalars().all():
        inv.admin_reminded = True
        for admin_id in settings.admin_ids:
            outbox.append((admin_id, f"⏳ رسید فاکتور #{inv.id} بیش از ۳۰ دقیقه است منتظر بررسی است."))
    await _deliver(bot, session, outbox)


async def _subscription_reminders(bot, session, settings, storage, now) -> None:
    outbox: list[tuple[int, str]] = []
    subs = (await session.execute(
        select(Subscription).where(Subscription.ends_at <= now + timedelta(days=3),
                                   Subscription.ends_at >= now - timedelta(days=30))
    )).scalars().all()
    for s in subs:
        later = (await session.execute(
            select(Subscription.id).where(Subscription.coach_id == s.coach_id, Subscription.ends_at > s.ends_at).limit(1)
        )).first()
        if later:  # تمدید شده؛ نیازی به یادآوری نیست
            continue
        coach = await session.get(Coach, s.coach_id)
        tg = coach.user.telegram_id
        end, left = as_utc(s.ends_at), as_utc(s.ends_at) - now
        if end <= now:
            if not s.expired_notified:
                s.expired_notified = True
                outbox.append((tg, "⛔ اشتراک شما تمام شد.\nلینک‌های عمومی برنامه‌ها غیرفعال شدند. "
                                         "تا ۷ روز برای تمدید فرصت دارید؛ با تمدید، برنامه‌ها و لینک‌ها دوباره فعال می‌شوند. "
                                         "در غیر این صورت پس از این مهلت برنامه‌ها برای همیشه حذف می‌شوند."))
        elif left <= timedelta(days=1):
            if not s.reminded_1d:
                s.reminded_1d = s.reminded_3d = True
                outbox.append((tg, f"⏰ اشتراک شما تا کمتر از یک روز دیگر ({fmt_date(end, True)}) تمام می‌شود."))
        elif not s.reminded_3d:
            s.reminded_3d = True
            outbox.append((tg, f"⏰ اشتراک شما تا {fmt_date(end)} اعتبار دارد. برای تمدید به «اشتراک من» بروید."))
    await _deliver(bot, session, outbox)


async def _purge_receipts(bot, session, settings, storage, now) -> None:
    await purge_receipts(session, storage, now)


JOBS = (_expire_invoices, _purge_plans, _purge_demos, _purge_orphans, _invoice_reminders,
        _subscription_reminders, _purge_receipts)


async def run_once(bot: Bot, session: AsyncSession, settings: Settings, storage: LocalStorage) -> None:
    """Each job is its own transaction, so one failing job cannot undo (or block) the others."""
    now = utcnow()
    for job in JOBS:
        try:
            await job(bot, session, settings, storage, now)
            await session.commit()
        except Exception:  # noqa: BLE001
            await session.rollback()
            log.exception("background job failed: %s", job.__name__)


async def purge_receipts(session: AsyncSession, storage: LocalStorage, now) -> None:
    """۲۴ ساعت پس از تأیید/رد: عکس و متن رسید پاک می‌شود؛ سابقه‌ی پرداخت (و hash ضدتکرار) می‌ماند."""
    paths: list[str] = []
    for inv in (await session.execute(select(Invoice).where(
            Invoice.status.in_([InvoiceStatus.APPROVED, InvoiceStatus.REJECTED, InvoiceStatus.REFUNDED]),
            Invoice.reviewed_at <= now - timedelta(hours=24),
            or_(Invoice.receipt_path.is_not(None), Invoice.receipt_file_id.is_not(None),
                Invoice.receipt_text.is_not(None))))).scalars().all():
        if inv.receipt_path:
            paths.append(inv.receipt_path)
        inv.receipt_path = inv.receipt_file_id = inv.receipt_text = None
    if paths:
        # Commit before removing files so a failed commit never loses a receipt.
        await session.commit()
        for rel in paths:
            storage.delete(rel)


async def run_forever(bot: Bot, session_factory: async_sessionmaker[AsyncSession], settings: Settings,
                      storage: LocalStorage) -> None:
    while True:
        try:
            async with session_factory() as session:
                await run_once(bot, session, settings, storage)
                await session.commit()
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            log.exception("خطا در کار پس‌زمینه")
        await asyncio.sleep(INTERVAL)
