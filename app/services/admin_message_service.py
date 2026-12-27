"""پیام‌رسانی ادمین: ارسال همگانی به همه‌ی کاربران ربات و پیام خصوصی با کد شخصی.

پیام می‌تواند متن، تصویر، یا تصویر با کپشن اختیاری باشد. تصویر فقط در حافظه
نگه داشته می‌شود و مستقیم به تلگرام فرستاده می‌شود؛ روی سرور ذخیره نمی‌شود.
ارسال‌ها با محدودیت نرخ تلگرام هماهنگ‌اند (فاصله‌ی زمانی بین پیام‌ها و احترام به
RetryAfter)، خطای هر گیرنده جدا ثبت می‌شود و ارسال همگانی تکراری/هم‌زمان پذیرفته نمی‌شود.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import time
import uuid

from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import BufferedInputFile
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ActivityEvent, User
from app.security.audit import record_audit
from app.services import activity_service
from app.utils.dates import as_utc, utcnow

log = logging.getLogger(__name__)

MAX_TEXT = 3500
MAX_CAPTION = 1024       # سقف کپشن عکس در تلگرام
MAX_IMAGE = 8 * 1024 * 1024
MAX_FAILURES = 20
SEND_GAP = 0.05          # ~20 پیام در ثانیه؛ پایین‌تر از سقف تلگرام (~30 در ثانیه)
DUPLICATE_WINDOW = 120   # ثانیه؛ جلوگیری از ارسال تصادفی دوباره‌ی همان محتوا
IDEMPOTENCY_WINDOW = 24 * 3600

ROLE_LABEL = {"coach": "مربی", "athlete": "ورزشکار", "admin": "مدیر", "visitor": "فعال‌نشده"}

_broadcast_lock = asyncio.Lock()


class MessageError(Exception):
    """خطای قابل‌نمایش درباره‌ی پیام ادمین."""


def clean_text(raw: str | None) -> str:
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        raise MessageError("متن پیام را بنویسید.")
    if len(text) > MAX_TEXT:
        raise MessageError(f"متن پیام حداکثر {MAX_TEXT} کاراکتر است.")
    return text


def clean_caption(raw: str | None) -> str:
    text = str(raw or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_CAPTION:
        raise MessageError(f"کپشن تصویر حداکثر {MAX_CAPTION} کاراکتر است.")
    return text


def detect_image(data: bytes | None) -> tuple[str, str] | None:
    """نوع واقعی تصویر از روی امضای فایل؛ (پسوند، mime) یا None."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "jpg", "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png", "image/png"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def prepare_image(data: bytes | None) -> tuple[bytes | None, str | None, str]:
    """اعتبارسنجی تصویر ورودی. خروجی: (بایت‌ها، پسوند، mime). چیزی ذخیره نمی‌شود."""
    if data is None:
        return None, None, ""
    if len(data) > MAX_IMAGE:
        raise MessageError("حجم تصویر حداکثر ۸ مگابایت است.")
    kind = detect_image(data)
    if kind is None:
        raise MessageError("فقط تصویر JPG، PNG یا WebP مجاز است.")
    return data, kind[0], kind[1]


def clean_content(raw_text: str | None, image: bytes | None) -> tuple[str, bytes | None, str | None]:
    """متن/کپشن و تصویر را برای ارسال آماده می‌کند. حداقل یکی از متن یا تصویر لازم است."""
    img, ext, _mime = prepare_image(image)
    if img is not None:
        return clean_caption(raw_text), img, ext
    return clean_text(raw_text), None, None


def content_hash(text: str, image: bytes | None) -> str:
    image_part = hashlib.sha256(image).hexdigest() if image is not None else "text"
    return hashlib.sha256((image_part + "\n" + (text or "")).encode("utf-8")).hexdigest()[:32]


def new_request_id() -> str:
    return "m" + uuid.uuid4().hex[:16]


def role_key(user: User) -> str:
    value = getattr(user.role, "value", user.role)
    return {None: "visitor", "COACH": "coach", "ATHLETE": "athlete", "ADMIN": "admin"}.get(value, "visitor")


def role_label(user: User) -> str:
    key = role_key(user)
    return {"coach": "مربی", "athlete": "ورزشکار", "admin": "مدیر", "visitor": "فعال‌نشده"}[key]


def recipient_view(user: User) -> dict:
    return {
        "user_id": user.id, "name": user.full_name or "", "username": user.username or "",
        "personal_code": user.personal_code or "", "telegram_id": user.telegram_id,
        "role": role_key(user), "role_label": role_label(user), "active": bool(user.is_active),
    }


async def count_users(session: AsyncSession) -> int:
    return int(await session.scalar(select(func.count(User.id))) or 0)


async def _recent_events(session: AsyncSession, event_type: str, actor_user_id: int | None, limit: int = 20):
    stmt = select(ActivityEvent).where(ActivityEvent.event_type == event_type)
    if actor_user_id is not None:
        stmt = stmt.where(ActivityEvent.actor_user_id == actor_user_id)
    return (await session.execute(stmt.order_by(ActivityEvent.id.desc()).limit(limit))).scalars().all()


async def _find_replay(session: AsyncSession, event_type: str, actor_user_id: int | None,
                       request_id: str | None, now) -> dict | None:
    if not request_id:
        return None
    for ev in await _recent_events(session, event_type, actor_user_id):
        data = ev.new_value or {}
        if data.get("request_id") != request_id:
            continue
        if (now - as_utc(ev.created_at)).total_seconds() > IDEMPOTENCY_WINDOW:
            break
        if isinstance(data.get("result"), dict):
            return data["result"]
    return None


async def _send_one(bot, chat_id: int, text: str, *, image: bytes | None = None, filename: str = "image.jpg",
                    file_id: str | None = None, retries: int = 2) -> tuple[str, str, str | None]:
    """ارسال یک پیام (متن یا تصویر) بدون HTML. خروجی: (sent|blocked|failed, دلیل، file_id عکس)."""
    for attempt in range(retries + 1):
        try:
            if image is not None:
                photo = file_id or BufferedInputFile(image, filename)
                sent = await bot.send_photo(chat_id, photo, caption=text or None, parse_mode=None)
                photos = getattr(sent, "photo", None) or []
                new_id = photos[-1].file_id if photos else None
                return "sent", "", new_id
            await bot.send_message(chat_id, text, parse_mode=None)
            return "sent", "", None
        except TelegramRetryAfter as exc:
            wait = min(max(int(getattr(exc, "retry_after", 1)), 1), 60)
            log.warning("محدودیت نرخ تلگرام | chat=%s | انتظار=%ss", chat_id, wait)
            if attempt >= retries:
                return "failed", "محدودیت نرخ تلگرام", None
            await asyncio.sleep(wait + 0.2)
        except TelegramForbiddenError:
            return "blocked", "ربات مسدود شده یا گفتگو بسته است", None
        except TelegramAPIError as exc:
            log.warning("ارسال پیام ادمین ناموفق | chat=%s | %s", chat_id, exc)
            return "failed", "خطای تلگرام", None
        except (asyncio.TimeoutError, OSError) as exc:
            log.warning("ارتباط با تلگرام ناموفق | chat=%s | %s", chat_id, exc)
            return "failed", "خطای ارتباط", None
    return "failed", "خطای تلگرام", None


def summary_text(result: dict) -> str:
    lines = []
    if result.get("media") == "photo":
        lines.append("نوع پیام: 🖼 تصویر")
    lines += [f"کل گیرندگان: {result['total']}",
              f"✅ ارسال‌شده: {result['sent']}",
              f"⚠️ ناموفق: {result['failed']}",
              f"🚫 مسدودکرده‌ی ربات: {result['blocked']}"]
    failures = result.get("failures") or []
    if failures:
        lines.append("\n<b>نمونه‌ی خطاها</b>")
        for item in failures[:10]:
            who = item.get("name") or item.get("code") or item.get("chat_id")
            lines.append(f"• {who}: {item.get('reason') or 'ناموفق'}")
    return "\n".join(lines)


async def broadcast(bot, session: AsyncSession, raw_text: str | None = None, *, image: bytes | None = None,
                    request_id: str | None = None, actor_user_id: int | None = None,
                    actor_telegram_id: int | None = None, gap: float = SEND_GAP) -> dict:
    """ارسال همگانی به همه‌ی کاربران ثبت‌شده. پیام می‌تواند متن، تصویر یا تصویر با کپشن باشد."""
    text, img, ext = clean_content(raw_text, image)
    filename = f"image.{ext or 'jpg'}"
    media = "photo" if img is not None else ""
    if _broadcast_lock.locked():
        raise MessageError("یک ارسال همگانی دیگر در حال انجام است؛ تا پایان آن صبر کنید.")
    async with _broadcast_lock:
        now = utcnow()
        replay = await _find_replay(session, "admin.broadcast", actor_user_id, request_id, now)
        if replay is not None:
            return replay | {"duplicate": True}
        fingerprint = content_hash(text, img)
        for ev in await _recent_events(session, "admin.broadcast", actor_user_id):
            data = ev.new_value or {}
            if data.get("text_hash") != fingerprint or not (data.get("sent") or 0):
                continue
            if (now - as_utc(ev.created_at)).total_seconds() < DUPLICATE_WINDOW:
                raise MessageError("همین پیام همین چند لحظه پیش ارسال شده است؛ برای جلوگیری از ارسال تکراری "
                                   "کمی بعد دوباره تلاش کنید.")
            break
        users = (await session.execute(select(User).order_by(User.id))).scalars().all()
        targets = [{"chat_id": u.telegram_id, "name": u.full_name or "", "code": u.personal_code or ""} for u in users]
        started = time.monotonic()
        sent = failed = blocked = 0
        failures: list[dict] = []
        photo_file_id: str | None = None
        for i, t in enumerate(targets):
            if img is not None:
                # اولین ارسال موفق، file_id تلگرام را می‌دهد؛ بقیه‌ی گیرندگان همان file_id را می‌گیرند.
                status, reason, fid = await _send_one(bot, t["chat_id"], text, image=img, filename=filename,
                                                      file_id=photo_file_id)
                if status == "sent" and fid and not photo_file_id:
                    photo_file_id = fid
            else:
                status, reason, _ = await _send_one(bot, t["chat_id"], text)
            if status == "sent":
                sent += 1
            elif status == "blocked":
                blocked += 1
                if len(failures) < MAX_FAILURES:
                    failures.append({"name": t["name"], "code": t["code"], "chat_id": t["chat_id"], "reason": reason})
            else:
                failed += 1
                if len(failures) < MAX_FAILURES:
                    failures.append({"name": t["name"], "code": t["code"], "chat_id": t["chat_id"], "reason": reason})
            if gap and i + 1 < len(targets):
                await asyncio.sleep(gap)
        result = {"total": len(targets), "sent": sent, "failed": failed, "blocked": blocked,
                  "failures": failures, "duration_ms": int((time.monotonic() - started) * 1000),
                  "request_id": request_id, "duplicate": False, "media": media}
        await activity_service.record(
            session, actor_user_id=actor_user_id, target_coach_id=None,
            event_type="admin.broadcast", entity_type="broadcast", entity_id=(request_id or "")[:64],
            summary=f"پیام همگانی برای {len(targets)} کاربر ارسال شد (موفق: {sent})",
            new_value={"request_id": request_id, "text_hash": fingerprint, "media": media,
                       "total": len(targets), "sent": sent, "failed": failed, "blocked": blocked,
                       "result": result})
        await record_audit(session, action="admin.broadcast", actor_user_id=actor_user_id,
                           actor_telegram_id=actor_telegram_id, target_type="broadcast",
                           target_id=request_id, details={"total": len(targets), "sent": sent,
                                                          "failed": failed, "blocked": blocked,
                                                          "media": media or "text"})
        await session.flush()
        # بایت‌های تصویر فقط محلی بودند؛ مرجعی نگه داشته نمی‌شود.
        img = None
        return result


async def send_private(bot, session: AsyncSession, user: User, raw_text: str | None = None, *,
                       image: bytes | None = None, request_id: str | None = None,
                       actor_user_id: int | None = None, actor_telegram_id: int | None = None) -> dict:
    """ارسال پیام خصوصی (متن یا تصویر) به یک کاربر؛ گیرنده در خروجی برگردانده می‌شود."""
    text, img, ext = clean_content(raw_text, image)
    filename = f"image.{ext or 'jpg'}"
    media = "photo" if img is not None else ""
    recipient = recipient_view(user)
    now = utcnow()
    event_type = "admin.message_private"
    replay = await _find_replay(session, event_type, actor_user_id, request_id, now)
    if replay is not None:
        return replay | {"duplicate": True}
    status, reason, _ = await _send_one(bot, user.telegram_id, text, image=img, filename=filename)
    result = {"ok": status == "sent", "status": status, "error": reason, "recipient": recipient,
              "request_id": request_id, "duplicate": False, "media": media}
    await activity_service.record(
        session, actor_user_id=actor_user_id, target_coach_id=None,
        event_type=event_type, entity_type="user", entity_id=str(user.id),
        summary=f"پیام خصوصی برای کاربر {user.id} ({'ارسال شد' if result['ok'] else 'ناموفق'})",
        new_value={"request_id": request_id, "user_id": user.id, "status": status, "media": media,
                   "result": result})
    await record_audit(session, action=event_type, actor_user_id=actor_user_id,
                       actor_telegram_id=actor_telegram_id, target_type="user", target_id=user.id,
                       details={"status": status, "error": reason or None, "request_id": request_id,
                                "media": media or "text"})
    await session.flush()
    img = None
    return result
