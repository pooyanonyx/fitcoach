"""مدیریت کدهای تخفیف در پنل ادمین ربات: ساخت، فعال/غیرفعال، آمار مصرف و فهرست استفاده‌های موفق."""
from __future__ import annotations

from datetime import timedelta

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.states import AdminStates
from app.database.models import DiscountCode, Invoice, Role, User
from app.handlers.helpers import arg, btn, kb, reusable, show
from app.security.audit import record_audit
from app.security.authorization import AuthContext
from app.services import discount_service as disc
from app.utils.dates import as_utc, fmt_date, utcnow
from app.utils.text import esc, money, parse_int

router = Router(name="admin_discounts")
router.message.filter(RoleFilter(Role.ADMIN))
router.callback_query.filter(RoleFilter(Role.ADMIN))


def _status(dc: DiscountCode) -> str:
    if not dc.active:
        return "🔴 غیرفعال"
    if dc.expires_at and as_utc(dc.expires_at) <= utcnow():
        return "⌛ منقضی"
    if dc.max_uses and dc.used_count >= dc.max_uses:
        return "🚫 پر شده"
    return "🟢 فعال"


def _applies(dc: DiscountCode) -> str:
    return disc.APPLIES.get(dc.applies_to, "همه‌ی محصولات")


async def _list(target, session: AsyncSession, notice: str = ""):
    codes = await disc.list_codes(session)
    lines = ["<b>🎟 کدهای تخفیف</b>"]
    rows = [[btn("➕ ساخت کد تخفیف جدید", "af:dc:new")]]
    if not codes:
        lines.append("\nهنوز کد تخفیفی ساخته نشده است.")
    for dc in codes:
        remaining = "نامحدود" if not dc.max_uses else f"{dc.used_count}/{dc.max_uses}"
        exp = f" · تا {fmt_date(dc.expires_at)}" if dc.expires_at else ""
        lines.append(f"#{dc.id} <code>{esc(dc.code)}</code> | {esc(disc.describe(dc))} | {_status(dc)} | "
                     f"استفاده: {remaining} | {esc(_applies(dc))}{exp}")
        rows.append([btn(f"✏️ مدیریت {dc.code}", f"af:dd:{dc.id}")])
    rows.append([btn("⬅️ بازگشت", "af:h")])
    await show(target, ((notice + "\n\n") if notice else "") + "\n".join(lines)[:4000], kb(rows))


@router.message(F.text == M.A_DISCOUNTS)
async def discounts_menu(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _list(message, session)


@router.callback_query(F.data.startswith("af:dc:list:"))
async def discounts_list_cb(cb: CallbackQuery, session: AsyncSession):
    await _list(cb, session, notice=None if cb.data.endswith("0") else "ذخیره شد.")


@router.callback_query(F.data == "af:dc:new")
async def discount_new(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.discount_code)
    await state.update_data(dco={})
    await show(cb, "🎟 <b>کد تخفیف جدید</b>\nکد را بفرستید (۳ تا ۲۴ نویسه‌ی انگلیسی/عدد، مثلاً NOWRUZ1405):",
               kb([[btn("⬅️ انصراف", "af:dc:list:0")]]))


@router.message(AdminStates.discount_code, F.text)
async def discount_new_code(message: Message, state: FSMContext):
    try:
        code = disc.clean_code(message.text)
    except disc.DiscountError as exc:
        await message.answer(f"⚠️ {exc}",
                             reply_markup=kb([[btn("⬅️ انصراف", "af:dc:list:0")]]))
        return
    data = await state.get_data()
    dco = data.get("dco") or {}
    dco["code"] = code
    await state.update_data(dco=dco)
    await state.set_state(AdminStates.discount_kind)
    await message.answer(f"کد: <code>{code}</code>\nنوع تخفیف را انتخاب کنید:",
                         reply_markup=kb([[btn("📊 درصدی", "af:dc:kind:percent"),
                                           btn("💵 مبلغ ثابت", "af:dc:kind:fixed")],
                                          [btn("⬅️ انصراف", "af:dc:list:0")]]))


@router.callback_query(F.data.startswith("af:dc:kind:"))
async def discount_new_kind(cb: CallbackQuery, state: FSMContext):
    kind = cb.data.split(":")[3]
    if kind not in disc.KINDS:
        await cb.answer("نوع نامعتبر", show_alert=True)
        return
    data = await state.get_data()
    dco = data.get("dco") or {}
    dco["kind"] = kind
    await state.update_data(dco=dco)
    await state.set_state(AdminStates.discount_value)
    hint = "درصد تخفیف را بفرستید (۱ تا ۱۰۰):" if kind == "percent" else "مبلغ تخفیف به تومان را بفرستید:"
    await show(cb, hint, kb([[btn("⬅️ بازگشت", "af:dc:list:0")]]))


@router.message(AdminStates.discount_value, F.text)
async def discount_new_value(message: Message, state: FSMContext):
    dco = (await state.get_data()).get("dco") or {}
    kind = dco.get("kind", "percent")
    hi = 100 if kind == "percent" else 10**11
    value = parse_int(message.text, 1, hi)
    if value is None:
        await message.answer("عدد معتبر بفرستید.",
                             reply_markup=kb([[btn("⬅️ انصراف", "af:dc:list:0")]]))
        return
    dco["value"] = value
    await state.update_data(dco=dco)
    await state.set_state(AdminStates.discount_max_uses)
    await message.answer("سقف تعداد استفاده‌ی موفق را بفرستید (۰ = نامحدود):",
                         reply_markup=kb([[btn("⬅️ انصراف", "af:dc:list:0")]]))


@router.message(AdminStates.discount_max_uses, F.text)
async def discount_new_max_uses(message: Message, state: FSMContext):
    uses = parse_int(message.text, 0, 10**7)
    if uses is None:
        await message.answer("عدد ۰ یا بیشتر بفرستید.",
                             reply_markup=kb([[btn("⬅️ انصراف", "af:dc:list:0")]]))
        return
    dco = (await state.get_data()).get("dco") or {}
    dco["max_uses"] = uses
    await state.update_data(dco=dco)
    await state.set_state(AdminStates.discount_days)
    await message.answer("چند روز اعتبار دارد؟ (۰ = بدون تاریخ انقضا):",
                         reply_markup=kb([[btn("⬅️ انصراف", "af:dc:list:0")]]))


@router.message(AdminStates.discount_days, F.text)
async def discount_new_days(message: Message, state: FSMContext):
    days = parse_int(message.text, 0, 3650)
    if days is None:
        await message.answer("عدد ۰ تا ۳۶۵۰ بفرستید.",
                             reply_markup=kb([[btn("⬅️ انصراف", "af:dc:list:0")]]))
        return
    dco = (await state.get_data()).get("dco") or {}
    dco["days"] = days
    await state.update_data(dco=dco)
    await state.set_state(AdminStates.discount_applies)
    await message.answer("این کد برای کدام محصولات باشد؟",
                         reply_markup=kb([[btn("همه‌ی محصولات", "af:dc:ap:all")],
                                          [btn("بسته‌های اعتبار", "af:dc:ap:credits"),
                                           btn("اشتراک ماهانه/سالانه", "af:dc:ap:subscription")],
                                          [btn("⬅️ انصراف", "af:dc:list:0")]]))


@router.callback_query(F.data.startswith("af:dc:ap:"))
async def discount_new_applies(cb: CallbackQuery, session: AsyncSession, auth: AuthContext,
                               state: FSMContext):
    applies = cb.data.split(":")[3]
    data = await state.get_data()
    dco = data.get("dco") or {}
    await state.clear()
    expires = utcnow() + timedelta(days=int(dco.get("days") or 0)) if int(dco.get("days") or 0) else None
    try:
        dc = await disc.create_code(
            session, code=dco.get("code", ""), kind=dco.get("kind", "percent"),
            value=int(dco.get("value") or 0), max_uses=int(dco.get("max_uses") or 0),
            expires_at=expires, applies_to=None if applies == "all" else applies,
            active=True, created_by_user_id=auth.user_id)
    except disc.DiscountError as exc:
        await show(cb, f"⚠️ {esc(str(exc))}", kb([[btn("⬅️ بازگشت", "af:dc:list:0")]]))
        return
    await record_audit(session, action="discount.created", actor_user_id=auth.user_id,
                       actor_telegram_id=auth.telegram_id, target_type="discount", target_id=dc.id,
                       details={"code": dc.code, "kind": dc.kind, "value": dc.value})
    await _list(cb, session, notice=f"✅ کد تخفیف {dc.code} ساخته شد.")


async def _detail(target, session: AsyncSession, dc: DiscountCode, notice: str = ""):
    rows = await disc.redemptions(session, dc.id)
    total = sum(int(r.amount) for r in rows)
    lines = [f"<b>🎟 کد <code>{esc(dc.code)}</code></b>",
             f"وضعیت: {_status(dc)}",
             f"نوع: {esc(disc.KINDS[dc.kind])} · مقدار: {esc(disc.describe(dc))}",
             f"سقف استفاده: {'نامحدود' if not dc.max_uses else dc.max_uses} · استفاده‌ی موفق: {dc.used_count}",
             f"محصولات: {esc(_applies(dc))}",
             f"انقضا: {fmt_date(dc.expires_at, True) if dc.expires_at else 'ندارد'}",
             f"مجموع تخفیف داده‌شده: {money(total)} تومان",
             f"ساخته‌شده: {fmt_date(dc.created_at)}"]
    buttons = [[btn("⛔ غیرفعال‌سازی" if dc.active else "✅ فعال‌سازی", f"af:dt:{dc.id}")],
               [btn(f"📜 استفاده‌های موفق ({len(rows)})", f"af:dr:{dc.id}")],
               [btn("⬅️ بازگشت", "af:dc:list:0")]]
    await show(target, ((notice + "\n\n") if notice else "") + "\n".join(lines), kb(buttons))


@router.callback_query(F.data.startswith("af:dd:"))
async def discount_detail(cb: CallbackQuery, session: AsyncSession):
    dc = await disc.get_by_id(session, arg(cb, 2))
    if dc is None:
        await cb.answer("کد تخفیف پیدا نشد.", show_alert=True)
        return
    await _detail(cb, session, dc)


@router.callback_query(F.data.startswith("af:dt:"))
async def discount_toggle(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    dc = await disc.get_by_id(session, arg(cb, 2))
    if dc is None:
        await cb.answer("کد تخفیف پیدا نشد.", show_alert=True)
        return
    await disc.update_code(session, dc, active=not dc.active, actor_user_id=auth.user_id)
    await record_audit(session, action="discount.toggled", actor_user_id=auth.user_id,
                       actor_telegram_id=auth.telegram_id, target_type="discount", target_id=dc.id,
                       details={"active": dc.active})
    await _detail(cb, session, dc, notice="✅ وضعیت تغییر کرد.")


@router.callback_query(F.data.startswith("af:dr:"))
async def discount_redemptions(cb: CallbackQuery, session: AsyncSession):
    dc = await disc.get_by_id(session, arg(cb, 2))
    if dc is None:
        await cb.answer("کد تخفیف پیدا نشد.", show_alert=True)
        return
    rows = await disc.redemptions(session, dc.id, limit=50)
    lines = [f"<b>📜 استفاده‌های موفق کد {esc(dc.code)}</b>"]
    if not rows:
        lines.append("هنوز استفاده‌ی تأییدشده‌ای ثبت نشده است.")
    for r in rows:
        inv = await session.get(Invoice, r.invoice_id)
        user = await session.get(User, inv.coach.user_id) if inv is not None else None
        who = (user.full_name or str(user.telegram_id)) if user is not None else f"مربی #{r.coach_id}"
        lines.append(f"فاکتور #{r.invoice_id} | {esc(who)} | تخفیف {money(r.amount)} | {fmt_date(r.created_at, True)}")
    await show(cb, "\n".join(lines)[:4000], kb([[btn("⬅️ بازگشت", f"af:dd:{dc.id}")]]))


def build_router() -> Router:
    return reusable(router)
