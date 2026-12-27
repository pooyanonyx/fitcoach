"""ارسال خروجی‌ها (PDF / Excel فایل؛ TXT پیام متنی). مشترک بین مربی و ورزشکار؛ بررسی مالکیت با فراخوان‌کننده است."""
from __future__ import annotations

from aiogram.types import BufferedInputFile, InlineKeyboardButton, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Program
from app.handlers.helpers import btn
from app.services import export_service as ex_svc
from app.services.storage import LocalStorage
from app.utils.text import esc

KINDS = ("pdf", "xlsx", "txt", "msg")


def export_rows(prefix: str, program_id: int) -> list[list[InlineKeyboardButton]]:
    """دکمه‌های خروجی؛ prefix مثل 'exp' (مربی) یا 'at' (ورزشکار). خروجی فقط با انتخاب صریح ساخته می‌شود."""
    rows = [[btn("📄 PDF", f"{prefix}:pdf:{program_id}"), btn("📊 Excel", f"{prefix}:xlsx:{program_id}"),
             btn("📝 TXT", f"{prefix}:txt:{program_id}")]]
    if prefix == "exp":   # لینک عمومی فقط در مسیر مربی
        rows.insert(0, [btn("🔗 اشتراک‌گذاری با لینک عمومی", f"lnk:menu:{program_id}")])
    return rows


async def deliver(message: Message, session: AsyncSession, files: LocalStorage, program: Program, kind: str) -> None:
    if kind in ("txt", "msg"):     # «msg»: دکمه‌ی قدیمیِ پیام‌های قبلی
        view = await ex_svc.build_view(session, files, program, (await message.bot.me()).username)
        for text in ex_svc.build_messages(view):
            await message.answer(text, disable_web_page_preview=True)
        return
    view = await ex_svc.build_view(session, files, program)
    if kind == "pdf":
        await message.answer_document(BufferedInputFile(await ex_svc.build_file("pdf", view), ex_svc.safe_filename(program.title, "pdf")),
                                      caption=esc(program.title))
    elif kind == "xlsx":
        await message.answer_document(BufferedInputFile(await ex_svc.build_file("xlsx", view), ex_svc.safe_filename(program.title, "xlsx")),
                                      caption=esc(program.title))
