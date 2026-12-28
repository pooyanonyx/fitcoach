from __future__ import annotations

import logging
from datetime import datetime, timedelta

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Exercise, Notification
from app.services import gif
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, utcnow
from app.utils.text import esc

log = logging.getLogger(__name__)


async def safe_send(bot: Bot, chat_id: int, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> bool:
    """ارسال اعلان؛ خطا (مثلاً مسدودکردن ربات) هرگز جریان اصلی را خراب نمی‌کند."""
    try:
        await bot.send_message(chat_id, text, reply_markup=reply_markup)
        return True
    except TelegramAPIError as exc:
        log.warning("اعلان ارسال نشد | chat=%s | %s", chat_id, exc)
        return False


async def enqueue(session: AsyncSession, chat_id: int, *, kind: str, text: str,
                  dedupe_key: str | None = None, expires_at: datetime | None = None,
                  now: datetime | None = None) -> Notification | None:
    """Add one notification to the durable outbox. Return None for a duplicate dedupe key."""
    now = as_utc(now) if now is not None else utcnow()
    if dedupe_key:
        exists = (await session.execute(
            select(Notification.id).where(Notification.dedupe_key == dedupe_key).limit(1)
        )).first()
        if exists:
            return None
    row = Notification(dedupe_key=dedupe_key, recipient_telegram_id=int(chat_id), kind=kind[:40],
                       text=text, status="PENDING", attempts=0, next_attempt_at=now,
                       expires_at=as_utc(expires_at) if expires_at is not None else None,
                       created_at=now)
    try:
        if dedupe_key:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
        else:
            session.add(row)
            await session.flush()
    except IntegrityError:
        return None
    return row


async def enqueue_admins(session: AsyncSession, admin_ids, *, kind: str, text: str,
                         dedupe_key: str | None = None, expires_at: datetime | None = None,
                         now: datetime | None = None) -> int:
    """Queue the same alert for each admin; each admin gets one row per dedupe key."""
    count = 0
    for admin_id in admin_ids:
        key = f"{dedupe_key}:{admin_id}" if dedupe_key else None
        if await enqueue(session, admin_id, kind=kind, text=text, dedupe_key=key,
                         expires_at=expires_at, now=now) is not None:
            count += 1
    return count


async def deliver_pending(bot: Bot, session: AsyncSession, now: datetime, *,
                          retry_minutes: int = 5, max_attempts: int = 5, limit: int = 50) -> dict:
    """Send due notifications with retry backoff.

    Attempts are claimed and committed before Telegram is called, so a failed commit never
    causes a message. A temporary Telegram error keeps the row for a later retry; a permanent
    failure after max attempts is kept as FAILED for admin visibility.
    """
    now = as_utc(now) if now is not None else utcnow()
    expired = (await session.execute(
        select(Notification).where(Notification.status == "PENDING", Notification.expires_at.is_not(None),
                                   Notification.expires_at <= now).limit(200)
    )).scalars().all()
    for row in expired:
        row.status = "EXPIRED"
    due = (await session.execute(
        select(Notification).where(Notification.status == "PENDING",
                                   or_(Notification.next_attempt_at.is_(None), Notification.next_attempt_at <= now))
        .order_by(Notification.id).limit(max(1, limit))
    )).scalars().all()
    if not due:
        if expired:
            await session.commit()
        return {"sent": 0, "failed": 0}
    retry = max(1, int(retry_minutes))
    for row in due:
        row.attempts = (row.attempts or 0) + 1
        row.next_attempt_at = now + timedelta(minutes=retry)
    await session.commit()   # flags + claimed attempts are durable before any send
    sent = failed = 0
    for row in due:
        try:
            await bot.send_message(row.recipient_telegram_id, row.text, parse_mode=None)
        except Exception as exc:  # noqa: BLE001 (notification failure must not stop other rows)
            failed += 1
            row.last_error = str(exc)[:300]
            if row.attempts >= max_attempts:
                row.status = "FAILED"
                row.next_attempt_at = None
            else:
                delay = retry * (2 ** min(row.attempts - 1, 6))
                row.next_attempt_at = now + timedelta(minutes=delay)
            log.warning("اعلان ارسال نشد | id=%s | chat=%s | attempt=%s | %s",
                        row.id, row.recipient_telegram_id, row.attempts, exc)
        else:
            sent += 1
            row.status = "SENT"
            row.sent_at = utcnow()
            row.last_error = None
            row.next_attempt_at = None
    await session.commit()
    return {"sent": sent, "failed": failed}


async def stats(session: AsyncSession) -> dict:
    rows = (await session.execute(select(Notification.status, func.count()).group_by(Notification.status))).all()
    counts = {str(status): int(n) for status, n in rows}
    return {key.lower(): counts.get(key, 0) for key in ("PENDING", "SENT", "FAILED", "EXPIRED")}


async def purge_old(session: AsyncSession, cutoff: datetime) -> int:
    res = await session.execute(delete(Notification).where(Notification.status != "PENDING",
                                                          Notification.created_at < as_utc(cutoff))
                                .execution_options(synchronize_session=False))
    return int(res.rowcount or 0)


async def send_exercise_media(bot: Bot, storage: LocalStorage, chat_id: int, ex: Exercise,
                              caption: str | None = None, only: str | None = None) -> bool:
    """نمایش رسانه‌های حرکت؛ هر ترکیبی از GIF، تصویر، MP4 و لینک.

    only=None → همه‌ی رسانه‌های موجود؛ وگرنه فقط همان نوع ('gif' | 'image' | 'mp4' | 'url').
    لینک ویدئو به‌صورت دکمه‌ی «👁 مشاهده ویدئو» روی اولین پیامِ نمایش‌داده‌شده می‌نشیند.
    ابتدا file_id تلگرام (سریع) و در صورت خطا فایل محلی؛ نبودن یک رسانه هرگز خطا نمی‌دهد.
    """
    cap = caption if caption is not None else f"<b>{esc(ex.name)}</b>"
    want = lambda k: only in (None, k)  # noqa: E731
    markup = None
    if ex.video_url and want("url"):
        markup = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="👁 مشاهده ویدئو", url=ex.video_url)]])

    async def _send(send, arg, file_id, path, text, mk, fallback=None, url=None) -> bool:
        # ترتیب: file_id تلگرام (سریع) → فایل محلی → آدرس (مثلاً GIF پیش‌فرضِ هنوز ذخیره‌نشده؛ تلگرام خودش می‌گیرد)
        usable = storage.exists(path)
        if usable and path.lower().endswith(".gif") and gif.inspect(storage.read(path)) is None:
            usable = False     # فایل بریده/خراب هرگز فرستاده نمی‌شود
            log.warning("GIF محلی ناقص است | ex=%s", ex.id)
        sources = ([file_id] if file_id else []) + ([FSInputFile(storage.resolve(path))] if usable else []) \
            + ([url] if url else [])
        for src in sources:
            try:
                sent = await send(chat_id, **{arg: src}, caption=text, reply_markup=mk)
                if arg == "animation" and isinstance(sent, Message) and sent.animation is None:
                    log.warning("تلگرام GIF را به‌صورت انیمیشن نپذیرفت | ex=%s", ex.id)
                return True
            except TelegramAPIError as exc:
                log.warning("ارسال رسانه ناموفق | ex=%s | %s", ex.id, exc)
        if fallback and storage.exists(path):  # مثلاً عکس بزرگ‌تر از سقف sendPhoto → به‌صورت فایل
            try:
                await fallback(chat_id, document=FSInputFile(storage.resolve(path)), caption=text, reply_markup=mk)
                return True
            except TelegramAPIError as exc:
                log.warning("ارسال سند ناموفق | ex=%s | %s", ex.id, exc)
        return False

    shown = 0
    gif_failed = False

    def next_caption(label: str) -> str:
        return cap if shown == 0 else f"{esc(ex.name)} · {label}"

    def next_markup():
        return markup if shown == 0 else None

    if ex.has_gif and want("gif"):
        sent_gif = await _send(bot.send_animation, "animation", ex.gif_file_id, ex.gif_path,
                               next_caption("🎞 GIF"), next_markup(), url=ex.gif_source_url)
        shown += sent_gif
        gif_failed = not sent_gif
    if ex.has_image and want("image"):
        shown += await _send(bot.send_photo, "photo", ex.image_file_id, ex.image_path,
                             next_caption("🖼 تصویر"), next_markup(), fallback=bot.send_document)
    if ex.has_mp4 and want("mp4"):
        shown += await _send(bot.send_video, "video", ex.video_file_id, ex.video_path,
                             next_caption("🎬 ویدیو"), next_markup())
    if shown:
        if gif_failed:
            await bot.send_message(chat_id, f"⚠️ GIF حرکت «{esc(ex.name)}» ارسال نشد؛ کمی بعد دوباره امتحان کنید.")
        return True
    if markup is not None:  # فقط لینک (یا فایل‌ها در دسترس نیستند)
        await bot.send_message(chat_id, cap, reply_markup=markup)
        return True
    text = "برای این حرکت رسانه‌ای ثبت نشده است." if not ex.has_media else "فایل رسانه در دسترس نیست."
    await bot.send_message(chat_id, f"{cap}\n{text}")
    return False
