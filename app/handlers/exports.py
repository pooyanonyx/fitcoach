"""ارسال خروجی‌ها (PDF / Excel فایل؛ TXT پیام متنی). مشترک بین مربی و ورزشکار؛ بررسی مالکیت با فراخوان‌کننده است."""
from __future__ import annotations

from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile, InlineKeyboardButton, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Athlete, Program
from app.handlers.helpers import btn
from app.services import export_service as ex_svc, html_export
from app.services.storage import LocalStorage
from app.utils.text import esc

KINDS = ("pdf", "xlsx", "txt", "msg")


def export_rows(prefix: str, program_id: int, to_athlete: bool = False) -> list[list[InlineKeyboardButton]]:
    """دکمه‌های خروجی؛ prefix مثل 'exp' (مربی) یا 'at' (ورزشکار). خروجی فقط با انتخاب صریح ساخته می‌شود."""
    rows = [[btn("📄 PDF", f"{prefix}:pdf:{program_id}"), btn("📊 Excel", f"{prefix}:xlsx:{program_id}"),
             btn("📝 TXT", f"{prefix}:txt:{program_id}")]]
    if prefix == "exp":   # خروجی HTML و لینک فقط در مسیر مربی
        rows.insert(0, [btn("🔗 اشتراک‌گذاری با لینک عمومی", f"lnk:menu:{program_id}")])
        rows.append([btn("🌐 HTML (با حرکات متحرک)", f"exp:html:{program_id}")])
        if to_athlete:
            rows.append([btn("📤 ارسال HTML به ورزشکار", f"exp:htmlsend:{program_id}")])
    return rows


async def _html_file(message: Message, session: AsyncSession, files: LocalStorage, program: Program):
    result = await html_export.build_html(session, files, program, message.bot)
    athlete = await session.get(Athlete, program.athlete_id) if program.athlete_id is not None else None
    name = f"{program.title} {athlete.user.full_name or ''}" if athlete else program.title
    notes = []
    if result.missing:
        notes.append(f"⚠️ رسانه‌ی {result.missing} حرکت در دسترس نبود.")
    if result.too_large:
        notes.append(f"⚠️ رسانه‌ی {result.too_large} حرکت به‌خاطر سقف حجم گنجانده نشد.")
    return BufferedInputFile(result.content, ex_svc.safe_filename(name, "html")), notes, athlete


def _caption(program: Program, notes: list[str]) -> str:
    return "\n".join([esc(program.title), "فایل را دانلود کنید و با مرورگر (مثلاً Chrome) باز کنید.", *notes])


async def send_html_to_athlete(message: Message, session: AsyncSession, files: LocalStorage, program: Program) -> bool:
    """فراخوان‌کننده باید مالکیت برنامه و رابطه‌ی مربی/ورزشکار را بررسی کرده باشد."""
    document, notes, athlete = await _html_file(message, session, files, program)
    try:
        await message.bot.send_document(athlete.user.telegram_id, document, caption=_caption(program, notes))
    except TelegramAPIError:
        await message.answer("⚠️ ارسال به ورزشکار ناموفق بود؛ شاید ربات را مسدود کرده است.")
        return False
    await message.answer("\n".join(["✅ فایل HTML برای ورزشکار ارسال شد.", *notes]))
    return True


async def deliver(message: Message, session: AsyncSession, files: LocalStorage, program: Program, kind: str) -> None:
    if kind == "html":
        document, notes, _ = await _html_file(message, session, files, program)
        await message.answer_document(document, caption=_caption(program, notes))
        return
    if kind in ("txt", "msg"):     # «msg»: دکمه‌ی قدیمیِ پیام‌های قبلی
        view = await ex_svc.build_view(session, files, program, (await message.bot.me()).username)
        for text in ex_svc.build_messages(view):
            await message.answer(text, disable_web_page_preview=True)
        return
    view = await ex_svc.build_view(session, files, program)
    if kind == "pdf":
        await message.answer_document(BufferedInputFile(ex_svc.build_pdf(view), ex_svc.safe_filename(program.title, "pdf")),
                                      caption=esc(program.title))
    elif kind == "xlsx":
        await message.answer_document(BufferedInputFile(ex_svc.build_xlsx(view), ex_svc.safe_filename(program.title, "xlsx")),
                                      caption=esc(program.title))
