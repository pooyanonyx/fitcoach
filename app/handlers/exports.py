"""ارسال خروجی‌ها (PDF / Excel / TXT / پیام متنی). مشترک بین مربی و ورزشکار؛ بررسی مالکیت با فراخوان‌کننده است."""
from __future__ import annotations

from aiogram.types import BufferedInputFile, InlineKeyboardButton, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Program
from app.handlers.helpers import btn
from app.services import export_service as ex_svc
from app.services.storage import LocalStorage
from app.utils.text import esc

KINDS = ("pdf", "xlsx", "txt", "msg")


def export_rows(prefix: str, program_id: int, *, with_message: bool = True) -> list[list[InlineKeyboardButton]]:
    """دکمه‌های خروجی؛ prefix مثل 'exp' (مربی) یا 'at' (ورزشکار). فایل فقط با انتخاب صریح ساخته می‌شود."""
    rows = [[btn("📄 PDF", f"{prefix}:pdf:{program_id}"), btn("📊 Excel", f"{prefix}:xlsx:{program_id}"),
             btn("📝 TXT", f"{prefix}:txt:{program_id}")]]
    if with_message:
        rows.append([btn("💬 متن قابل‌کپی (پیام)", f"{prefix}:msg:{program_id}")])
    return rows


async def deliver(message: Message, session: AsyncSession, files: LocalStorage, program: Program, kind: str) -> None:
    view = await ex_svc.build_view(session, files, program)
    if kind == "pdf":
        await message.answer_document(BufferedInputFile(ex_svc.build_pdf(view), ex_svc.safe_filename(program.title, "pdf")),
                                      caption=esc(program.title))
    elif kind == "xlsx":
        await message.answer_document(BufferedInputFile(ex_svc.build_xlsx(view), ex_svc.safe_filename(program.title, "xlsx")),
                                      caption=esc(program.title))
    elif kind == "txt":
        await message.answer_document(BufferedInputFile(ex_svc.build_text(view).encode("utf-8"),
                                                        ex_svc.safe_filename(program.title, "txt")),
                                      caption=esc(program.title))
    elif kind == "msg":
        text = ex_svc.build_message(view)
        if text is not None:
            await message.answer(text, disable_web_page_preview=True)
        else:  # در یک پیام نمی‌گنجد → فایل TXT
            await message.answer_document(BufferedInputFile(ex_svc.build_text(view).encode("utf-8"),
                                                            ex_svc.safe_filename(program.title, "txt")),
                                          caption="برنامه طولانی است؛ به‌صورت فایل TXT ارسال شد.")
