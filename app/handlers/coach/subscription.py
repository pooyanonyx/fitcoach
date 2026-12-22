"""اشتراک مربی، فاکتور، ارسال رسید و حالت شبیه‌سازی."""
from __future__ import annotations

import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, CopyTextButton, InlineKeyboardButton, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import menus as M
from app.bot.states import CoachStates
from app.config import Settings
from app.database.models import Invoice, InvoiceStatus, Plan, Role
from app.handlers.helpers import arg, btn, current_coach, kb, show
from app.security.authorization import AuthContext
from app.services import payment_service as pay, settings_service as cfg, subscription_service as subs
from app.services.notification_service import safe_send
from app.services.payment_notify import send_review
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, fmt_date, utcnow
from app.utils.text import esc, format_card, money

log = logging.getLogger(__name__)
from app.services import credit_service, payment_service, referral_service, wallet_service

router = Router(name="coach_subscription")


class BuyerFilter(BaseFilter):
    """مربی، یا کاربر هنوز فعال‌نشده (خرید بدون کد). ورزشکار و ادمین نه."""

    async def __call__(self, event, role: Role | None = None, auth: AuthContext | None = None) -> bool:
        return role == Role.COACH or (role is None and auth is not None and auth.is_active)


router.message.filter(BuyerFilter())
router.callback_query.filter(BuyerFilter())


def menu_button() -> list:
    return [btn(M.BACK, "nav:home")]
MAX_RECEIPT_BYTES = 10 * 1024 * 1024


def invoice_text(inv: Invoice, minutes_left: int) -> str:
    card = (f"💳 شماره کارت: <code>{format_card(inv.card_number)}</code>\n👤 به نام: {esc(inv.card_owner) or '—'}\n"
            if inv.card_number else "💳 (حالت شبیه‌سازی: اطلاعات کارت تنظیم نشده)\n")
    label = (inv.product.title if inv.product_id and inv.product is not None
             else subs.PLAN_LABEL.get(inv.plan, inv.plan.value))
    breakdown = f"💰 مبلغ کل: {money(inv.original_amount if inv.original_amount is not None else inv.amount)} تومان\n"
    if inv.wallet_used:
        breakdown += (f"👛 از کیف پول: {money(inv.wallet_used)} تومان\n"
                      f"💵 قابل پرداخت: <b>{money(inv.amount)}</b> تومان\n")
    else:
        breakdown += f"💵 قابل پرداخت: <b>{money(inv.amount)}</b> تومان\n"
    return (f"🧾 <b>فاکتور #{inv.id}</b> — {esc(label)}\n"
            f"{breakdown}{card}"
            f"⏳ اعتبار فاکتور: {minutes_left} دقیقه (تا {fmt_date(inv.expires_at, True)})\n\n"
            "⚠️ مبلغ قابل پرداخت را دقیق واریز کنید. پس از واریز، «پرداخت کردم» را بزنید و عکس رسید "
            "(یا متن آن با شماره پیگیری) را بفرستید.")


def invoice_keyboard(inv: Invoice):
    rows = []
    if inv.card_number:
        rows.append([InlineKeyboardButton(text="📋 کپی شماره کارت",
                                          copy_text=CopyTextButton(text=format_card(inv.card_number)))])
    rows.append([btn("✅ پرداخت کردم | ارسال رسید", f"sub:rc:{inv.id}")])
    if inv.is_simulated:
        rows.append([btn("🧪 شبیه‌سازی پرداخت (توسعه)", f"sub:sim:{inv.id}")])
    rows.append([btn("❌ لغو فاکتور", f"sub:x:{inv.id}")])
    rows.append(menu_button())
    return kb(rows)


def _minutes_left(inv: Invoice) -> int:
    return max(1, int((as_utc(inv.expires_at) - utcnow()).total_seconds() // 60))


@router.message(F.text.in_({M.C_SUB, M.V_BUY}))
async def sub_menu(message: Message, session: AsyncSession, auth: AuthContext, settings: Settings, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    end = await subs.active_until(session, coach.id) if coach else None
    if end and end > utcnow():
        status = f"✅ فعال تا <b>{fmt_date(end)}</b> ({(end - utcnow()).days} روز مانده)"
    elif end:
        status = (f"⛔ منقضی‌شده در {fmt_date(end)}\nبرنامه‌های قبلی را می‌توانید ببینید و خروجی بگیرید؛ "
                  "برای ساخت برنامه‌ی جدید تمدید کنید.")
    else:
        status = "طرح را انتخاب کنید؛ پس از تأیید پرداخت حساب مربی خودکار فعال می‌شود."
    if coach:
        status += f"\n{await credit_service.summary(session, coach.id)}"
        status += f"\n👛 موجودی کیف پول: <b>{money(await wallet_service.balance(session, coach.id))}</b> تومان"
    status += f"\n<i>{credit_service.RULES}</i>"
    pm, py = await cfg.get_value(session, settings, "price_monthly"), await cfg.get_value(session, settings, "price_yearly")
    await message.answer(
        f"<b>اشتراک مربی</b>\n{status}\n\nتعداد ورزشکار نامحدود است.\n"
        "💡 موجودی کیف پول به‌صورت خودکار (کامل یا بخشی) از مبلغ فاکتور کسر می‌شود.",
        reply_markup=kb([[btn(f"ماهانه — {money(pm)} تومان", "sub:buy:MONTHLY")],
                         [btn(f"سالانه — {money(py)} تومان", "sub:buy:YEARLY")],
                         [btn("📦 بسته‌های اعتبار", "fin:p"), btn("👛 کیف پول", "fin:w")],
                         [btn("🎁 کد معرف و پاداش", "fin:r")],
                         [btn("🧾 فاکتورهای من", "sub:list")], menu_button()]))


async def _invoice_list(message: Message, session: AsyncSession, auth: AuthContext):
    coach = await current_coach(session, auth)
    rows = [] if coach is None else (await session.execute(
        select(Invoice).where(Invoice.coach_id == coach.id).order_by(Invoice.id.desc()).limit(10))).scalars().all()
    lines = [f"#{i.id} | {subs.PLAN_LABEL[i.plan]} | {money(i.amount)} تومان | {pay.STATUS_LABEL[i.status]}"
             + (f"\nدلیل رد: {esc(i.reject_reason)}" if i.reject_reason else "") for i in rows]
    buttons = [[btn(f"💳 ادامه‌ی پرداخت #{i.id}", f"sub:show:{i.id}")]
               for i in rows if i.status == InvoiceStatus.PENDING and not pay.is_expired(i)]
    buttons.append(menu_button())
    await message.answer("<b>فاکتورهای من</b>\n" + ("\n".join(lines) or "هنوز فاکتوری ندارید."),
                         reply_markup=kb(buttons))


@router.message(F.text == M.V_INVOICES)
async def invoices_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _invoice_list(message, session, auth)


@router.callback_query(F.data == "sub:list")
async def invoices_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _invoice_list(cb.message, session, auth)
    await cb.answer()


@router.message(F.text == M.V_HELP)
async def buy_help(message: Message, role: Role | None):
    await message.answer("<b>راهنمای خرید</b>\n۱) «خرید اشتراک مربی» و طرح را انتخاب کنید.\n"
                         "۲) مبلغ را کارت‌به‌کارت کنید.\n۳) «پرداخت کردم» را بزنید و رسید را بفرستید.\n"
                         "۴) پس از تأیید ادمین، منوی مربی خودکار باز می‌شود.", reply_markup=M.menu_for_role(role))


@router.callback_query(F.data.startswith(("sub:buy:", "sub:pkg:")))
async def buy(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, settings: Settings):
    coach = await pay.coach_for_purchase(session, auth.user_id)
    try:
        if cb.data.startswith("sub:pkg:"):
            inv = await pay.create_invoice(session, settings, coach.id, None,
                                           product_id=int(cb.data.split(":")[2]))
        else:
            inv = await pay.create_invoice(session, settings, coach.id, Plan(cb.data.split(":")[2]))
    except (pay.PaymentError, ValueError) as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await session.commit()
    if inv.status == InvoiceStatus.APPROVED:
        await cb.message.answer("✅ پرداخت کامل از کیف پول انجام شد و محصول فعال شد.\n"
                                + await credit_service.summary(session, coach.id))
        await cb.answer()
        return
    await cb.message.answer(invoice_text(inv, _minutes_left(inv)), reply_markup=invoice_keyboard(inv))
    await cb.answer()


@router.callback_query(F.data.startswith("sub:show:"))
async def show_invoice(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    inv = await _own_pending(cb, session, auth)
    if inv:
        await cb.message.answer(invoice_text(inv, _minutes_left(inv)), reply_markup=invoice_keyboard(inv))
        await cb.answer()


async def _own_pending(cb: CallbackQuery, session: AsyncSession, auth: AuthContext) -> Invoice | None:
    coach = await current_coach(session, auth)
    inv = await pay.get_open_invoice(session, coach.id, arg(cb, 2)) if coach else None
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
        try:
            await pay.cancel(session, inv.id, coach_id=inv.coach_id)
        except pay.PaymentError as exc:
            await cb.answer(str(exc), show_alert=True)
            return
        await state.clear()
        await show(cb, f"فاکتور #{inv.id} لغو شد." + (" سهم کیف پول برگشت." if inv.wallet_used else ""),
                   kb([menu_button()]))


@router.callback_query(F.data.startswith("sub:rc:"))
async def ask_receipt(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    inv = await _own_pending(cb, session, auth)
    if inv:
        await state.set_state(CoachStates.receipt)
        await state.update_data(invoice_id=inv.id)
        await cb.message.answer("📸 عکس رسید را بفرستید (یا متن رسید با شماره پیگیری).",
                                reply_markup=M.back_keyboard())
        await cb.answer()


async def _notify_admins(bot: Bot, session: AsyncSession, settings: Settings, inv: Invoice) -> None:
    dup = await pay.find_duplicate(session, inv.receipt_hash, inv.id) if inv.receipt_hash else None
    for admin_id in settings.admin_ids:
        await send_review(bot, admin_id, inv, dup)


async def _pending_invoice(session: AsyncSession, auth: AuthContext, state: FSMContext) -> Invoice | None:
    """فاکتورِ انتخاب‌شده؛ و اگر حالت گفتگو از دست رفته (مثلاً ری‌استارت)، آخرین فاکتور منتظر پرداخت."""
    coach = await current_coach(session, auth)
    if coach is None:
        return None
    wanted = (await state.get_data()).get("invoice_id")
    if wanted:
        return await pay.get_open_invoice(session, coach.id, wanted)
    inv = (await session.execute(select(Invoice).where(
        Invoice.coach_id == coach.id, Invoice.status == InvoiceStatus.PENDING)
        .order_by(Invoice.id.desc()).limit(1))).scalar_one_or_none()
    return inv if inv and not pay.is_expired(inv) else None


async def _receipt_common(message: Message, session, auth, state, bot, settings, role, files: LocalStorage, *,
                          file_id: str | None = None, data: bytes | None = None, ext: str = "jpg",
                          text: str | None = None):
    inv = await _pending_invoice(session, auth, state)
    if inv is None:
        await state.clear()
        await message.answer("فاکتور منتظر پرداختی ندارید.", reply_markup=M.menu_for_role(role))
        return
    path = fhash = None
    if data is not None:
        fhash = pay.sha256(data)
        path = files.new_path("receipts", ext)
        files.write(path, data)
    try:
        await pay.submit_receipt(session, inv, file_id=file_id, path=path, file_hash=fhash, text=text)
    except pay.PaymentError as exc:
        files.delete(path)
        await state.clear()
        await message.answer(f"⚠️ {esc(str(exc))}", reply_markup=M.menu_for_role(role))
        return
    await session.commit()   # رسید پیش از اطلاع‌رسانی ذخیره شود
    await state.clear()
    await message.answer("✅ رسید دریافت شد و برای بررسی ادمین ارسال شد. نتیجه به شما اطلاع داده می‌شود.",
                         reply_markup=M.menu_for_role(role))
    await _notify_admins(bot, session, settings, inv)


async def _download(message: Message, bot: Bot, file_id: str) -> bytes | None:
    try:
        buf = await bot.download(file_id)
        return buf.read()
    except TelegramAPIError as exc:
        log.warning("دانلود رسید ناموفق: %s", exc)
        await message.answer("دریافت عکس از تلگرام ناموفق بود؛ دوباره بفرستید.")
        return None


@router.message(StateFilter(CoachStates.receipt, None), F.photo)
async def receipt_photo(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                        bot: Bot, settings: Settings, files: LocalStorage, role: Role | None):
    photo = message.photo[-1]
    if (photo.file_size or 0) > MAX_RECEIPT_BYTES:
        await message.answer("حجم عکس زیاد است.")
        return
    data = await _download(message, bot, photo.file_id)
    if data is not None:
        await _receipt_common(message, session, auth, state, bot, settings, role, files,
                              file_id=photo.file_id, data=data)


@router.message(StateFilter(CoachStates.receipt, None), F.document)
async def receipt_doc(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                      bot: Bot, settings: Settings, files: LocalStorage, role: Role | None):
    doc = message.document
    if not (doc.mime_type or "").startswith("image/") or (doc.file_size or 0) > MAX_RECEIPT_BYTES:
        await message.answer("فقط تصویر رسید (حداکثر ۱۰MB) پذیرفته می‌شود.")
        return
    data = await _download(message, bot, doc.file_id)
    if data is not None:
        await _receipt_common(message, session, auth, state, bot, settings, role, files,
                              file_id=doc.file_id, data=data, ext=doc.mime_type.split("/")[1] or "jpg")


@router.message(CoachStates.receipt, F.text, ~F.text.startswith("/"))
async def receipt_text(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                       bot: Bot, settings: Settings, files: LocalStorage, role: Role | None):
    body = message.text.strip()
    if len(body) < 5:
        await message.answer("متن رسید خیلی کوتاه است؛ مبلغ، تاریخ و شماره پیگیری را بنویسید.")
        return
    await _receipt_common(message, session, auth, state, bot, settings, role, files, text=body[:1000])


@router.message(CoachStates.receipt)
async def receipt_other(message: Message):
    await message.answer("عکس یا متن رسید را بفرستید، یا «🔙 منوی اصلی» را بزنید.")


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
