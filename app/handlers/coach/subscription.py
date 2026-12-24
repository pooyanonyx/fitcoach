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
from app.database.models import Invoice, InvoiceStatus, Plan, Role, User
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
    original = inv.original_amount if inv.original_amount is not None else inv.amount
    breakdown = f"💰 مبلغ اصلی: {money(original)} تومان\n"
    if inv.discount_amount:
        breakdown += f"🎟 تخفیف: -{money(inv.discount_amount)} تومان\n"
    if inv.wallet_used:
        breakdown += f"👛 از کیف پول: -{money(inv.wallet_used)} تومان\n"
    breakdown += f"💵 قابل پرداخت: <b>{money(inv.amount)}</b> تومان\n"
    if inv.referral_code:
        breakdown += (f"🎁 کد معرف ثبت شد؛ پس از تأیید پرداخت {money(referral_service.BUYER_REWARD)} تومان "
                      "به کیف پول شما و پاداش پلکانی به معرف اضافه می‌شود.\n")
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


async def _sub_menu_payload(session: AsyncSession, auth: AuthContext, settings: Settings):
    await pay.ensure_default_products(session)
    coach = await current_coach(session, auth)
    end = await subs.active_until(session, coach.id) if coach else None
    if end and end > utcnow():
        status = f"✅ فعال تا <b>{fmt_date(end)}</b> ({subs.days_left(end)} روز مانده)"
    elif end:
        status = (f"⛔ منقضی‌شده در {fmt_date(end)}\nلینک‌های عمومی برنامه‌ها غیرفعال شده‌اند. "
                  "تا ۷ روز برای تمدید فرصت دارید؛ با تمدید، برنامه‌ها و لینک‌ها دوباره فعال می‌شوند. "
                  "در غیر این صورت پس از این مهلت حذف می‌شوند. برنامه‌های قبلی را می‌توانید ببینید و خروجی بگیرید.")
    else:
        status = "طرح را انتخاب کنید؛ پس از تأیید پرداخت حساب مربی خودکار فعال می‌شود."
    if coach:
        status += f"\n{await credit_service.summary(session, coach.id)}"
        status += f"\n👛 موجودی کیف پول: <b>{money(await wallet_service.balance(session, coach.id))}</b> تومان"
        if coach.demo_expires_at is not None and coach.demo_converted_at is None and coach.demo_started_at is not None:
            if as_utc(coach.demo_expires_at) > utcnow():
                left = subs.days_left(coach.demo_expires_at)
                status += (f"\n🎁 <b>دوره‌ی آزمایشی ۳ روزه فعال است</b> — تا {fmt_date(coach.demo_expires_at, True)}"
                           f" ({left} روز مانده). با خرید اشتراک، حساب شما دائمی می‌شود و داده‌هایتان حفظ می‌شود.")
            else:
                status += "\n⌛ دوره‌ی آزمایشی ۳ روزه به پایان رسیده است."
    status += f"\n<i>{credit_service.RULES}</i>"
    products = await pay.list_products(session, kind="subscription", active_only=True)
    monthly = next((p for p in products if p.plan == Plan.MONTHLY), None)
    yearly = next((p for p in products if p.plan == Plan.YEARLY), None)
    text = (
        f"<b>اشتراک مربی</b>\n{status}\n\nتعداد ورزشکار نامحدود است.\n"
        "💡 هنگام خرید می‌توانید کد تخفیف، کد معرف و موجودی کیف پول را با هم استفاده کنید.")
    rows = []
    if monthly is not None:
        rows.append([btn(f"ماهانه — {money(monthly.price)} تومان", "sub:buy:MONTHLY")])
    if yearly is not None:
        rows.append([btn(f"سالانه — {money(yearly.price)} تومان", "sub:buy:YEARLY")])
    if not rows:
        text += "\n\n⚠️ فعلاً محصول اشتراک فعالی برای خرید تنظیم نشده است."
    if coach:
        rows += [[btn("📦 بسته‌های اعتبار", "fin:p"), btn("👛 کیف پول", "fin:w")],
                 [btn("🎁 کد معرف و پاداش", "fin:r")]]
    else:
        rows.append([btn("📦 بسته‌های اعتبار", "fin:p")])
    rows += [[btn("🧾 فاکتورهای من", "sub:list")], menu_button()]
    markup = kb(rows)
    return text, markup


@router.message(F.text.in_({M.C_SUB, M.V_BUY}))
async def sub_menu(message: Message, session: AsyncSession, auth: AuthContext, settings: Settings, state: FSMContext):
    await state.clear()
    text, markup = await _sub_menu_payload(session, auth, settings)
    await message.answer(text, reply_markup=markup)


async def _invoice_list(target, session: AsyncSession, auth: AuthContext):
    coach = await current_coach(session, auth)
    rows = [] if coach is None else (await session.execute(
        select(Invoice).where(Invoice.coach_id == coach.id).order_by(Invoice.id.desc()).limit(10))).scalars().all()
    lines = [f"#{i.id} | {subs.PLAN_LABEL[i.plan]} | {money(i.amount)} تومان | {pay.STATUS_LABEL[i.status]}"
             + (f"\nدلیل رد: {esc(i.reject_reason)}" if i.reject_reason else "") for i in rows]
    buttons = [[btn(f"💳 ادامه‌ی پرداخت #{i.id}", f"sub:show:{i.id}")]
               for i in rows if i.status == InvoiceStatus.PENDING and not pay.is_expired(i)]
    buttons.append(menu_button())
    await show(target, "<b>فاکتورهای من</b>\n" + ("\n".join(lines) or "هنوز فاکتوری ندارید."), kb(buttons))


@router.message(F.text == M.V_INVOICES)
async def invoices_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _invoice_list(message, session, auth)


@router.callback_query(F.data == "sub:list")
async def invoices_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _invoice_list(cb, session, auth)
    await cb.answer()


@router.callback_query(F.data == "sub:menu")
async def sub_menu_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, settings: Settings):
    text, markup = await _sub_menu_payload(session, auth, settings)
    await show(cb, text, markup)


@router.message(F.text == M.V_HELP)
async def buy_help(message: Message, role: Role | None):
    await message.answer("<b>راهنمای خرید</b>\n۱) «🛒 خرید اشتراک» و طرح را انتخاب کنید.\n"
                         "۲) مبلغ را کارت‌به‌کارت کنید.\n۳) «پرداخت کردم» را بزنید و رسید را بفرستید.\n"
                         "۴) پس از تأیید ادمین، منوی مربی خودکار باز می‌شود.", reply_markup=M.menu_for_role(role))


async def _checkout_render(target, session: AsyncSession, settings: Settings, state: FSMContext,
                           auth: AuthContext, role: Role | None = None, notice: str = ""):
    data = await state.get_data()
    co = data.get("co")
    if not co:
        await show(target, "سفارش فعالی نیست؛ از «اشتراک من» یا «بسته‌های اعتبار» شروع کنید.")
        return
    coach = await pay.coach_for_purchase(session, auth.user_id)
    plan = Plan(co["plan"]) if co.get("plan") else None
    try:
        q = await pay.quote(session, settings, coach.id, plan, product_id=co.get("product_id"),
                            use_wallet=co.get("use_wallet", True),
                            discount_code=co.get("discount"), referral_code=co.get("referral"),
                            use_saved_referral=not co.get("ref_off"))
    except (pay.PaymentError, ValueError) as exc:
        # کد ذخیره‌شده دیگر معتبر نیست؛ پاک و دوباره محاسبه می‌شود
        if co.get("discount") or co.get("referral"):
            co["discount"], co["referral"] = None, None
            await state.update_data(co=co)
            q = await pay.quote(session, settings, coach.id, plan, product_id=co.get("product_id"),
                                use_wallet=co.get("use_wallet", True),
                                use_saved_referral=not co.get("ref_off"))
            notice = "⚠️ " + str(exc)
        else:
            raise
    label = q["product"].title if q["product"] else subs.PLAN_LABEL.get(q["plan"], q["plan"].value)
    lines = [f"<b>🧾 تسویه‌ی خرید</b> — {esc(label)}",
             f"💰 قیمت اصلی: {money(q['price'])} تومان"]
    if q["discount"]:
        lines.append(f"🎟 تخفیف ({q['discount'].code}): -{money(q['discount_amount'])} تومان")
    else:
        lines.append("🎟 کد تخفیف: ثبت نشده")
    if q["referral"]:
        lines.append(f"🎁 کد معرف: {q['referral']['code']} — پس از تأیید پرداخت "
                     f"{money(q['referral_reward'])} تومان به کیف پول شما اضافه می‌شود")
    else:
        lines.append("🎁 کد معرف: ثبت نشده")
    lines.append(f"👛 موجودی کیف پول: {money(q['wallet_balance'])} تومان"
                 + (f" (کسر: {money(q['wallet_used'])})" if q['wallet_used'] else ""))
    lines.append(f"💵 قابل پرداخت با کارت: <b>{money(q['payable'])}</b> تومان")
    lines.append("\n<i>کد تخفیف، کیف پول و کد معرف با هم قابل استفاده‌اند. پاداش معرف فقط پس از "
                 "تأیید پرداخت توسط ادمین پرداخت می‌شود.</i>")
    rows = [[btn("🎟 " + ("تغییر کد تخفیف" if q["discount"] else "ورود کد تخفیف"), "chk:d"),
             btn("🎁 " + ("تغییر کد معرف" if q["referral"] else "ورود کد معرف"), "chk:r")]]
    if q["discount"]:
        rows.append([btn("✖️ حذف کد تخفیف", "chk:xd")])
    if q["referral"]:
        rows.append([btn("✖️ حذف کد معرف", "chk:xr")])
    rows.append([btn(("✅" if co.get("use_wallet", True) else "▫️") + " استفاده از کیف پول", "chk:w")])
    rows.append([btn("✅ ثبت سفارش و صدور فاکتور", "chk:ok")])
    rows.append([btn("⬅️ انصراف", "chk:back")])
    await show(target, ((notice + "\n\n") if notice else "") + "\n".join(lines), kb(rows), notice or None)


@router.callback_query(F.data.startswith(("sub:buy:", "sub:pkg:")))
async def buy(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, settings: Settings,
              state: FSMContext):
    from app.database.models import User as _User
    from app.services import referral_service as _refs
    _user = await session.get(_User, auth.user_id) if auth.user_id else None
    try:
        _default_ref = (await _refs.resolve_for_purchase(session, _user)) if _user is not None else None
    except _refs.ReferralError:
        _default_ref = None   # saved code cannot be used by this buyer (e.g. already rewarded)
    if cb.data.startswith("sub:pkg:"):
        co = {"plan": None, "product_id": int(cb.data.split(":")[2]), "discount": None,
              "referral": _default_ref, "use_wallet": True}
    else:
        co = {"plan": cb.data.split(":")[2], "product_id": None, "discount": None,
              "referral": _default_ref, "use_wallet": True}
    await state.set_state(CoachStates.checkout)
    await state.update_data(co=co)
    try:
        await _checkout_render(cb, session, settings, state, auth)
    except (pay.PaymentError, ValueError) as exc:
        await state.clear()
        await cb.answer(str(exc), show_alert=True)


@router.callback_query(F.data == "chk:d")
async def checkout_discount_ask(cb: CallbackQuery, state: FSMContext):
    if not (await state.get_data()).get("co"):
        await cb.answer("سفارش فعالی نیست.", show_alert=True)
        return
    await state.set_state(CoachStates.checkout_discount)
    await show(cb, "🎟 کد تخفیف را بفرستید:", kb([[btn("⬅️ بازگشت", "chk:back")]]))


@router.callback_query(F.data == "chk:r")
async def checkout_referral_ask(cb: CallbackQuery, state: FSMContext):
    if not (await state.get_data()).get("co"):
        await cb.answer("سفارش فعالی نیست.", show_alert=True)
        return
    await state.set_state(CoachStates.checkout_referral)
    await show(cb, "🎁 کد معرف را بفرستید (پاداش فقط پس از تأیید پرداخت):",
               kb([[btn("⬅️ بازگشت", "chk:back")]]))


@router.message(CoachStates.checkout_discount, F.text)
async def checkout_discount_set(message: Message, session: AsyncSession, settings: Settings,
                               auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    co = data.get("co")
    if not co:
        await state.clear()
        return
    coach = await pay.coach_for_purchase(session, auth.user_id)
    raw = " ".join((message.text or "").split())[:24]
    if raw in ("-", "حذف", "بدون کد"):
        co["discount"] = None
    else:
        try:
            q = await pay.quote(session, settings, coach.id, Plan(co["plan"]) if co.get("plan") else None,
                                product_id=co.get("product_id"), use_wallet=False, discount_code=raw)
            co["discount"] = q["discount_code"]
        except pay.PaymentError as exc:
            await message.answer(f"⚠️ {esc(str(exc))}\nدوباره بفرستید یا «⬅️ بازگشت» را بزنید.",
                                 reply_markup=kb([[btn("⬅️ بازگشت", "chk:back")]]))
            return
    await state.update_data(co=co)
    await state.set_state(CoachStates.checkout)
    await _checkout_render(message, session, settings, state, auth, notice="✅ کد تخفیف ذخیره شد.")


@router.message(CoachStates.checkout_referral, F.text)
async def checkout_referral_set(message: Message, session: AsyncSession, settings: Settings,
                                auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    co = data.get("co")
    if not co:
        await state.clear()
        return
    coach = await pay.coach_for_purchase(session, auth.user_id)
    raw = " ".join((message.text or "").split())[:24]
    if raw in ("-", "حذف", "بدون کد"):
        co["referral"], co["ref_off"] = None, True
    else:
        try:
            q = await pay.quote(session, settings, coach.id, Plan(co["plan"]) if co.get("plan") else None,
                                product_id=co.get("product_id"), use_wallet=False, referral_code=raw)
            co["referral"], co["ref_off"] = q["referral_code"], False
            if q["referral_code"]:
                try:
                    u = await session.get(User, auth.user_id) if auth.user_id else None
                    if u is not None:
                        await referral_service.save_active_code(session, u, q["referral_code"])
                        await session.commit()
                except referral_service.ReferralError:
                    pass
        except pay.PaymentError as exc:
            await message.answer(f"⚠️ {esc(str(exc))}\nدوباره بفرستید یا «⬅️ بازگشت» را بزنید.",
                                 reply_markup=kb([[btn("⬅️ بازگشت", "chk:back")]]))
            return
    await state.update_data(co=co)
    await state.set_state(CoachStates.checkout)
    await _checkout_render(message, session, settings, state, auth, notice="✅ کد معرف ثبت شد (پس از تأیید پرداخت اعمال می‌شود).")


@router.callback_query(F.data.in_({"chk:xd", "chk:xr", "chk:w", "chk:back", "chk:ok"}))
async def checkout_actions(cb: CallbackQuery, session: AsyncSession, settings: Settings,
                           auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    co = data.get("co")
    if not co:
        await cb.answer("سفارش فعالی نیست.", show_alert=True)
        return
    if cb.data == "chk:back":
        await state.clear()
        text, markup = await _sub_menu_payload(session, auth, settings)
        await cb.message.answer(text, reply_markup=markup)
        await cb.answer()
        return
    if cb.data == "chk:xd":
        co["discount"] = None
        await state.update_data(co=co)
    elif cb.data == "chk:xr":
        co["referral"], co["ref_off"] = None, True
        await state.update_data(co=co)
    elif cb.data == "chk:w":
        co["use_wallet"] = not co.get("use_wallet", True)
        await state.update_data(co=co)
    elif cb.data == "chk:ok":
        coach = await pay.coach_for_purchase(session, auth.user_id)
        try:
            inv = await pay.create_invoice(
                session, settings, coach.id, Plan(co["plan"]) if co.get("plan") else None,
                product_id=co.get("product_id"), use_wallet=co.get("use_wallet", True),
                discount_code=co.get("discount"), referral_code=co.get("referral"),
                use_saved_referral=not co.get("ref_off"))
        except (pay.PaymentError, ValueError) as exc:
            await session.rollback()
            await show(cb, f"⚠️ {esc(str(exc))}", kb([[btn("⬅️ بازگشت به پرداخت", "chk:back")]]))
            return
        await state.clear()
        await session.commit()
        if inv.status == InvoiceStatus.APPROVED:
            await show(cb, "✅ پرداخت کامل از کیف پول انجام شد و محصول فعال شد.\n"
                           + await credit_service.summary(session, coach.id))
            return
        await cb.message.answer(invoice_text(inv, _minutes_left(inv)), reply_markup=invoice_keyboard(inv))
        await cb.answer()
        return
    await _checkout_render(cb, session, settings, state, auth)


@router.message(CoachStates.checkout)
async def checkout_wait(message: Message, session: AsyncSession, settings: Settings,
                        auth: AuthContext, state: FSMContext):
    if not (await state.get_data()).get("co"):
        await state.clear()
        return
    await _checkout_render(message, session, settings, state, auth)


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
    await message.answer("عکس یا متن رسید را بفرستید، یا «🏠 منوی اصلی» را بزنید.",
                         reply_markup=M.back_keyboard())


@router.callback_query(F.data.startswith("sub:sim:"))
async def simulate(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot, settings: Settings):
    if not settings.payment_simulation:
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
