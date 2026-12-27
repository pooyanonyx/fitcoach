from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from aiogram.types import FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

from app.database.models import Exercise
from app.services import gif
from app.services.storage import LocalStorage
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
