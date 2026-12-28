"""کارهای پس‌زمینه: انقضای فاکتور، یادآوری‌ها، هشدارهای سیستمی، پاک‌سازی و بکاپ."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

from aiogram import Bot
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.database.models import Coach, Invoice, InvoiceStatus, Plan, Subscription, User
from app.services import backup_service, cleanup_service, notification_service
from app.services import payment_service, settings_service as cfg
from app.services.notification_service import safe_send
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, fmt_date, utcnow

log = logging.getLogger(__name__)
INTERVAL = 60
BACKUP_INTERVAL = 24 * 3600
BACKUP_RETRY = 3600
NOTIFICATION_RETENTION_DAYS = 30


_last_orphan_scan = None
_next_backup_after = None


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


async def _deliver_due(bot, session, now) -> dict:
    retry = int(await cfg.get_value(session, "notify_retry_minutes"))
    return await notification_service.deliver_pending(bot, session, now, retry_minutes=retry)


async def _alert_admins(bot, session, settings, now, *, kind: str, base_key: str, text: str) -> None:
    """Queue one admin alert per configured interval and try to deliver it now."""
    if settings is None or not getattr(settings, "admin_ids", None):
        return
    if not await cfg.get_value(session, "notify_enabled"):
        return
    hours = max(1, int(await cfg.get_value(session, "notify_ops_alert_hours")))
    bucket = int(as_utc(now).timestamp() // (hours * 3600))
    await notification_service.enqueue_admins(session, settings.admin_ids, kind=kind, text=text,
                                              dedupe_key=f"{base_key}:{bucket}", now=now)
    await session.flush()
    await _deliver_due(bot, session, now)


async def _auto_backup(bot, session, settings, storage, now) -> None:
    """Daily database backup: one validated copy; a failed run keeps the previous copy."""
    global _next_backup_after
    if _next_backup_after is not None and now < _next_backup_after:
        return
    try:
        await backup_service.auto_backup(settings)
    except Exception:
        _next_backup_after = now + timedelta(seconds=BACKUP_RETRY)
        try:
            await _alert_admins(
                bot, session, settings, now, kind="backup_failed", base_key="backup_failed",
                text=("⚠️ بکاپ خودکار دیتابیس ناموفق بود.\n"
                      f"زمان: {fmt_date(now, True)}\n"
                      "آخرین بکاپ سالم دست‌نخورده می‌ماند. تلاش بعدی تا یک ساعت دیگر انجام می‌شود."))
        except Exception:  # noqa: BLE001 (an alert failure must not hide the backup error)
            await session.rollback()
            log.exception("ارسال هشدار خطای بکاپ ناموفق بود")
        raise
    _next_backup_after = now + timedelta(seconds=BACKUP_INTERVAL)


async def _purge_orphans(bot, session, settings, storage, now) -> None:
    global _last_orphan_scan
    if _last_orphan_scan is None or now - _last_orphan_scan > timedelta(hours=6):
        _last_orphan_scan = now
        await cleanup_service.purge_orphans(session, storage, now)


async def _invoice_reminders(bot, session, settings, storage, now) -> None:
    if not await cfg.get_value(session, "notify_enabled"):
        return
    expiry_min = int(await cfg.get_value(session, "notify_invoice_expiry_min"))
    review_min = int(await cfg.get_value(session, "notify_invoice_review_min"))
    for inv in (await session.execute(select(Invoice).where(
            Invoice.status == InvoiceStatus.PENDING, Invoice.expiry_reminded.is_(False),
            Invoice.expires_at <= now + timedelta(minutes=expiry_min), Invoice.expires_at > now))).scalars().all():
        inv.expiry_reminded = True
        await notification_service.enqueue(
            session, inv.coach.user.telegram_id, kind="invoice_expiry",
            dedupe_key=f"invoice_expiry:{inv.id}", expires_at=inv.expires_at, now=now,
            text=(f"⏰ کمتر از {expiry_min} دقیقه تا پایان مهلت فاکتور #{inv.id} مانده است. "
                  "اگر واریز کرده‌اید رسید را بفرستید."))
    for inv in (await session.execute(select(Invoice).where(
            Invoice.status == InvoiceStatus.RECEIPT_SENT, Invoice.admin_reminded.is_(False),
            Invoice.receipt_sent_at <= now - timedelta(minutes=review_min)))).scalars().all():
        inv.admin_reminded = True
        await notification_service.enqueue_admins(
            session, settings.admin_ids, kind="review_pending",
            dedupe_key=f"review_pending:{inv.id}", expires_at=now + timedelta(hours=24), now=now,
            text=(f"⏳ رسید فاکتور #{inv.id} بیش از {review_min} دقیقه است منتظر بررسی است."))
    await session.flush()
    await _deliver_due(bot, session, now)


async def _subscription_reminders(bot, session, settings, storage, now) -> None:
    if not await cfg.get_value(session, "notify_enabled"):
        return
    sub_days = int(await cfg.get_value(session, "notify_sub_days"))
    subs = (await session.execute(
        select(Subscription).where(Subscription.ends_at <= now + timedelta(days=sub_days),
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
        stamp = int(end.timestamp())
        if end <= now:
            if not s.expired_notified:
                s.expired_notified = True
                await notification_service.enqueue(
                    session, tg, kind="subscription_expired", dedupe_key=f"sub_expired:{s.id}:{stamp}",
                    expires_at=end + timedelta(days=7), now=now,
                    text=("⛔ اشتراک شما تمام شد.\nلینک‌های عمومی برنامه‌ها غیرفعال شدند. "
                          "تا ۷ روز برای تمدید فرصت دارید؛ با تمدید، برنامه‌ها و لینک‌ها دوباره فعال می‌شوند. "
                          "در غیر این صورت پس از این مهلت برنامه‌ها برای همیشه حذف می‌شوند."))
        elif left <= timedelta(days=1):
            if not s.reminded_1d:
                s.reminded_1d = s.reminded_3d = True
                await notification_service.enqueue(
                    session, tg, kind="subscription_1d", dedupe_key=f"sub_1d:{s.id}:{stamp}",
                    expires_at=end, now=now,
                    text=f"⏰ اشتراک شما تا کمتر از یک روز دیگر ({fmt_date(end, True)}) تمام می‌شود. برای تمدید به «اشتراک من» بروید.")
        elif not s.reminded_3d:
            s.reminded_3d = True
            await notification_service.enqueue(
                session, tg, kind="subscription_expiring", dedupe_key=f"sub_pre:{s.id}:{stamp}",
                expires_at=end, now=now,
                text=f"⏰ اشتراک شما تا {fmt_date(end)} اعتبار دارد. برای تمدید به «اشتراک من» بروید.")
    await session.flush()
    await _deliver_due(bot, session, now)


async def _demo_reminders(bot, session, settings, storage, now) -> None:
    if not await cfg.get_value(session, "notify_enabled"):
        return
    hours = int(await cfg.get_value(session, "notify_demo_hours"))
    paid = (select(Subscription.id).where(
        Subscription.coach_id == Coach.id, Subscription.plan != Plan.TRIAL, Subscription.ends_at > now).exists())
    rows = (await session.execute(
        select(Coach).join(User, User.id == Coach.user_id).where(
            Coach.demo_expires_at.is_not(None), Coach.demo_expires_at > now,
            Coach.demo_expires_at <= now + timedelta(hours=hours),
            Coach.demo_cleaned_at.is_(None), Coach.demo_converted_at.is_(None), ~paid)
    )).scalars().all()
    for coach in rows:
        end = as_utc(coach.demo_expires_at)
        await notification_service.enqueue(
            session, coach.user.telegram_id, kind="demo_expiring",
            dedupe_key=f"demo_expiring:{coach.id}:{int(end.timestamp())}", expires_at=end, now=now,
            text=(f"⏰ دوره‌ی آزمایشی شما تا {fmt_date(end, True)} اعتبار دارد. "
                  "پس از پایان آن، داده‌های آزمایشی پاک می‌شوند؛ برای حفظ داده‌ها اشتراک مربی تهیه کنید."))
    await session.flush()
    await _deliver_due(bot, session, now)


async def _deliver_notifications(bot, session, settings, storage, now) -> None:
    if not await cfg.get_value(session, "notify_enabled"):
        return
    await _deliver_due(bot, session, now)


async def _purge_receipts(bot, session, settings, storage, now) -> None:
    await purge_receipts(session, storage, now)


async def _purge_notifications(bot, session, settings, storage, now) -> None:
    await notification_service.purge_old(session, now - timedelta(days=NOTIFICATION_RETENTION_DAYS))


JOBS = (_expire_invoices, _purge_plans, _purge_demos, _purge_orphans, _invoice_reminders,
        _subscription_reminders, _demo_reminders, _purge_receipts, _purge_notifications,
        _auto_backup, _deliver_notifications)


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
            if job is _auto_backup:
                continue   # _auto_backup already queued its specific backup failure alert
            try:
                await _alert_admins(
                    bot, session, settings, now, kind="job_failed", base_key=f"job_failed:{job.__name__}",
                    text=(f"⚠️ یکی از کارهای پس‌زمینه‌ی FitCoach خطا داد: {job.__name__}\n"
                          f"زمان: {fmt_date(now, True)}\nجزئیات در لاگ سرور ثبت شد."))
            except Exception:  # noqa: BLE001
                await session.rollback()
                log.exception("ارسال هشدار خطای کار پس‌زمینه ناموفق بود")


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
