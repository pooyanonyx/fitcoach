"""اشتراک مربی، فاکتور، ارسال رسید و حالت شبیه‌سازی."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import menus as M
from app.bot.states import CoachStates
from app.config import Settings
from app.database.models import Invoice, InvoiceStatus, Plan
from app.handlers.helpers import arg, btn, current_coach, kb, show
from app.security.authorization import AuthContext
from app.services import payment_service as pay, settings_service as cfg, subscription_service as subs
from app.services.notification_service import safe_send
from app.services.payment_notify import send_review
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, fmt_date, utcnow
from app.utils.text import esc, format_card, money

log = logging.getLogger(__name__)
router = Router(name="coach_subscription")
MAX_RECEIPT_BYTES = 10 * 1024 * 1024


def invoice_text(inv: Invoice, minutes_left: int) -> str:
    card = (f"💳 شماره کارت: <code>{format_card(inv.card_number)}</code>\n👤 به نام: {esc(inv.card_owner) or '—'}\n"
            if inv.card_number else "💳 (حالت شبیه‌سازی: اطلاعات کارت تنظیم نشده)\n")
    return (f"🧾 <b>فاکتور #{inv.id}</b> — اشتراک {subs.PLAN_LABEL[inv.plan]}\n"
            f"💰 مبلغ: <b>{money(inv.amount)}</b> تومان\n{card}"
            f"⏳ اعتبار فاکتور: {minutes_left} دقیقه (تا {fmt_date(inv.expires_at, True)})\n\n"
            "پس از واریز، «ارسال رسید» را بزنید و عکس رسید را بفرستید.")


@router.message(F.text == M.C_SUB)
async def sub_menu(message: Message, session: AsyncSession, auth: AuthContext, settings: Settings, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    end = await subs.active_until(session, coach.id)
    if end and end > utcnow():
        status = f"✅ فعال تا <b>{fmt_date(end)}</b> ({(end - utcnow()).days} روز مانده)"
    elif end:
        status = (f"⛔ منقضی‌شده در {fmt_date(end)}\nبرنامه‌های قبلی را می‌توانید ببینید و خروجی بگیرید؛ "
                  "برای ساخت برنامه‌ی جدید تمدید کنید.")
    else:
        status = "هنوز اشتراکی ندارید."
    pm, py = await cfg.get_value(session, settings, "price_monthly"), await cfg.get_value(session, settings, "price_yearly")
    await message.answer(
        f"<b>اشتراک من</b>\n{status}\n\nتعداد ورزشکار نامحدود است.",
        reply_markup=kb([[btn(f"ماهانه — {money(pm)} تومان", "sub:buy:MONTHLY")],
                         [btn(f"سالانه — {money(py)} تومان", "sub:buy:YEARLY")]]))


@router.callback_query(F.data.startswith("sub:buy:"))
async def buy(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, settings: Settings):
    coach = await current_coach(session, auth)
    try:
        inv = await pay.create_invoice(session, settings, coach.id, Plan(cb.data.split(":")[2]))
    except (pay.PaymentError, ValueError) as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    rows = [[btn("📤 ارسال رسید", f"sub:rc:{inv.id}")]]
    if inv.is_simulated:
        rows.append([btn("🧪 شبیه‌سازی پرداخت (توسعه)", f"sub:sim:{inv.id}")])
    rows.append([btn("❌ لغو فاکتور", f"sub:x:{inv.id}")])
    minutes = max(1, int((as_utc(inv.expires_at) - utcnow()).total_seconds() // 60))
    await cb.message.answer(invoice_text(inv, minutes), reply_markup=kb(rows))
    await cb.answer()


async def _own_pending(cb: CallbackQuery, session: AsyncSession, auth: AuthContext) -> Invoice | None:
    coach = await current_coach(session, auth)
    inv = await pay.get_open_invoice(session, coach.id, arg(cb, 2))
    if inv is None or inv.status != InvoiceStatus.PENDING:
        await cb.answer("این فاکتور دیگر فعال نیست.", show_alert=True)
        return None
    if pay.is_expired(inv):
        await cb.answer("مهلت این فاکتور تمام شده است. فاکتور جدید بسازید.", show_alert=True)
        return None
    return inv


@router.callback_query(F.data.startswith("sub:x:"))
async def cancel_invoice(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    inv = await _own_pending(cb, session, auth)
    if inv:
        inv.status = InvoiceStatus.CANCELLED
        await state.clear()
        await show(cb, f"فاکتور #{inv.id} لغو شد.")


@router.callback_query(F.data.startswith("sub:rc:"))
async def ask_receipt(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    inv = await _own_pending(cb, session, auth)
    if inv:
        await state.set_state(CoachStates.receipt)
        await state.update_data(invoice_id=inv.id)
        await cb.message.answer("📸 عکس رسید پرداخت را بفرستید (برای انصراف /start).")
        await cb.answer()


async def _notify_admins(bot: Bot, session: AsyncSession, settings: Settings, inv: Invoice) -> None:
    dup = await pay.find_duplicate(session, inv.receipt_hash, inv.id) if inv.receipt_hash else None
    for admin_id in settings.admin_ids:
        await send_review(bot, admin_id, inv, dup)


async def _receipt_common(message: Message, session, auth, state, bot, settings, *, file_id, data: bytes | None, ext: str, files: LocalStorage):
    st = await state.get_data()
    coach = await current_coach(session, auth)
    inv = await pay.get_open_invoice(session, coach.id, st.get("invoice_id", 0))
    if inv is None:
        await state.clear()
        await message.answer("فاکتوری پیدا نشد.")
        return
    path = fhash = None
    if data is not None:
        fhash = pay.sha256(data)
        path = files.new_path("receipts", ext)
        files.write(path, data)
    try:
        await pay.submit_receipt(session, inv, file_id=file_id, path=path, file_hash=fhash)
    except pay.PaymentError as exc:
        files.delete(path)
        await state.clear()
        await message.answer(f"⚠️ {esc(str(exc))}")
        return
    await state.clear()
    await message.answer("✅ رسید دریافت شد و برای بررسی ادمین ارسال شد. نتیجه به شما اطلاع داده می‌شود.")
    await _notify_admins(bot, session, settings, inv)


@router.message(CoachStates.receipt, F.photo)
async def receipt_photo(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                        bot: Bot, settings: Settings, files: LocalStorage):
    photo = message.photo[-1]
    if (photo.file_size or 0) > MAX_RECEIPT_BYTES:
        await message.answer("حجم عکس زیاد است.")
        return
    buf = await bot.download(photo.file_id)
    await _receipt_common(message, session, auth, state, bot, settings, file_id=photo.file_id,
                          data=buf.read() if buf else None, ext="jpg", files=files)


@router.message(CoachStates.receipt, F.document)
async def receipt_doc(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                      bot: Bot, settings: Settings, files: LocalStorage):
    doc = message.document
    if not (doc.mime_type or "").startswith("image/") or (doc.file_size or 0) > MAX_RECEIPT_BYTES:
        await message.answer("فقط تصویر رسید (حداکثر ۱۰MB) پذیرفته می‌شود.")
        return
    buf = await bot.download(doc.file_id)
    await _receipt_common(message, session, auth, state, bot, settings, file_id=doc.file_id,
                          data=buf.read() if buf else None, ext=(doc.mime_type.split("/")[1] or "jpg"), files=files)


@router.message(CoachStates.receipt)
async def receipt_other(message: Message):
    await message.answer("لطفاً «عکس» رسید را بفرستید. برای انصراف /start را بزنید.")


@router.callback_query(F.data.startswith("sub:sim:"))
async def simulate(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot, settings: Settings):
    if not await cfg.get_value(session, settings, "payment_simulation"):
        await cb.answer("حالت شبیه‌سازی خاموش است.", show_alert=True)
        return
    inv = await _own_pending(cb, session, auth)
    if inv is None:
        return
    if not inv.is_simulated:
        await cb.answer("این فاکتور شبیه‌سازی نیست.", show_alert=True)
        return
    try:
        await pay.submit_receipt(session, inv, file_id=None, path=None, file_hash=None)
    except pay.PaymentError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await cb.message.answer("🧪 رسید آزمایشی ثبت شد؛ منتظر تأیید ادمین بمانید.")
    await cb.answer()
    await _notify_admins(bot, session, settings, inv)


def build_router() -> Router:
    from app.handlers.helpers import reusable
    return reusable(router)
