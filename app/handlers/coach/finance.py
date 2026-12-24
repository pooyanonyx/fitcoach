"""کیف پول، کد معرف و بسته‌های اعتبار برای مربی (و خرید بسته برای کاربر فعال‌نشده)."""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, CopyTextButton, InlineKeyboardButton, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.database.models import Role
from app.handlers.helpers import btn, current_coach, kb, reusable, show
from app.security.authorization import AuthContext
from app.services import credit_service, referral_service as refs, subscription_service as subs, wallet_service as wallet
from app.utils.dates import fmt_date, utcnow, as_utc
from app.utils.text import esc, money

router = Router(name="coach_finance")
KIND_FA = {
    "purchase": "پرداخت خرید", "refund": "برگشت کیف پول", "referral_reward": "پاداش معرفی",
    "referral_reversal": "برگشت پاداش", "admin_adjust": "تنظیم ادمین",
}
SOURCE_FA = {"sub": "اشتراک", "pkg": "بسته اعتبار", "admin": "تنظیم ادمین", "plan": "مصرف برنامه"}


def _back() -> list[list[InlineKeyboardButton]]:
    return [[btn("⬅️ بازگشت", "fin:h")], [btn(M.BACK, "nav:home")]]


def _home_rows() -> list[list[InlineKeyboardButton]]:
    return [[btn("👛 کیف پول", "fin:w"), btn("🎁 کد معرف", "fin:r")],
            [btn("📦 بسته‌های اعتبار", "fin:p")],
            [btn(M.BACK, "nav:home")]]


async def _home(target, session, auth):
    coach = await current_coach(session, auth)
    text = ("<b>💼 کیف پول و معرفی</b>\n\n"
            "موجودی کیف پول هنگام خرید اشتراک یا بسته‌ی اعتبار به‌صورت خودکار (کامل یا بخشی) کسر می‌شود.\n"
            "با کد معرف، پس از اولین خرید تأییدشده‌ی کاربر جدید، هر دو طرف پاداش کیف پول می‌گیرند.")
    if coach:
        end = await subs.active_until(session, coach.id)
        sub_line = ""
        if end and as_utc(end) > utcnow():
            sub_line = f"\n✅ اشتراک فعال تا <b>{fmt_date(end)}</b> ({(as_utc(end) - utcnow()).days} روز مانده)"
        elif end:
            sub_line = f"\n⛔ اشتراک منقضی از {fmt_date(end)}"
        else:
            sub_line = "\nاشتراک فعال ندارید."
        text += (f"\n\n👛 موجودی: <b>{money(await wallet.balance(session, coach.id))}</b> تومان"
                 f"{sub_line}\n{await credit_service.summary(session, coach.id)}")
    await show(target, text, kb(_home_rows()))


async def _wallet_screen(target, session, auth):
    coach = await current_coach(session, auth)
    if coach is None:
        return
    bal = await wallet.balance(session, coach.id)
    b = await credit_service.breakdown(session, coach.id)
    end = await subs.active_until(session, coach.id)
    sub_line = (f"✅ اشتراک فعال تا {fmt_date(end)} ({(as_utc(end) - utcnow()).days} روز مانده)"
                if end and as_utc(end) > utcnow() else (f"⛔ اشتراک منقضی از {fmt_date(end)}" if end else "اشتراک فعال ندارید."))
    lines = [f"<b>👛 کیف پول</b>\nموجودی: <b>{money(bal)}</b> تومان\nاشتراک: {sub_line}\n",
             "<b>🎯 اعتبار ساخت برنامه</b>",
             f"باقی‌مانده: <b>{b['remaining']}</b> (اشتراک: {b['included']}، بسته: {b['purchased']}، "
             f"ادمین: {b['admin']}، مصرف‌شده: {b['used']})",
             f"<i>{esc(credit_service.RULES)}</i>\n"]
    txs = await wallet.history(session, coach.id, 10)
    if txs:
        lines.append("<b>آخرین تراکنش‌ها</b>")
        for t in txs:
            sign = "➕" if t.amount > 0 else "➖"
            lines.append(f"{sign} {money(abs(t.amount))} | {esc(KIND_FA.get(t.kind, t.kind))}"
                         + (f" · {esc(t.description[:50])}" if t.description else "")
                         + f" | {fmt_date(t.created_at, True)}")
    else:
        lines.append("هنوز تراکنشی ندارید.")
    await show(target, "\n".join(lines)[:4000],
               kb([[btn("📦 بسته‌های اعتبار", "fin:p"), btn("🎁 کد معرف", "fin:r")], [btn("⬅️ بازگشت", "fin:h")]]))


async def _referral_screen(target, session, auth):
    coach = await current_coach(session, auth)
    if coach is None:
        return
    code = await refs.get_or_create_code(session, coach)
    link = refs.referral_link(code)
    qualified = await refs.qualified_count(session, coach.id)
    rows = await refs.list_for_coach(session, coach.id, 10)
    saved = getattr(coach.user, "active_referral_code", None)
    lines = [f"<b>🎁 کد معرف شما: <code>{code}</code></b>", f"لینک: {esc(link)}",
             (f"کد معرف فعال ذخیره‌شده برای خریدهای شما: <code>{esc(saved)}</code>" if saved else "هنوز کد معرفی برای خریدهای شما ذخیره نشده است."),
             f"معرفی‌های واجدشرایط: <b>{qualified}</b>", f"<i>{esc(refs.RULES)}</i>", ""]
    if rows:
        lines.append("<b>آخرین معرفی‌ها</b>")
        for r in rows:
            status = {"PENDING": "⏳ در انتظار اولین خرید", "REWARDED": "✅ پاداش داده شد",
                      "REVERSED": "↩️ برگشت‌خورده"}.get(r.status, r.status)
            lines.append(f"#{r.id} | {status}" + (f" | {money(r.reward_amount)}" if r.reward_amount else ""))
    rows_kb = [
        [InlineKeyboardButton(text="📋 کپی کد", copy_text=CopyTextButton(text=code))],
        [InlineKeyboardButton(text="📋 کپی لینک", copy_text=CopyTextButton(text=link))],
        [btn("⬅️ بازگشت", "fin:h")],
    ]
    await show(target, "\n".join(lines)[:4000], kb(rows_kb))


async def _packages_screen(target, session, settings, auth):
    from app.services import payment_service as pay
    await pay.ensure_default_products(session)
    products = await pay.list_products(session, kind="credits", active_only=True)
    coach = await current_coach(session, auth)
    bal = await wallet.balance(session, coach.id) if coach else 0
    end = await subs.active_until(session, coach.id) if coach else None
    sub_line = (f"✅ اشتراک فعال تا {fmt_date(end)} ({(as_utc(end) - utcnow()).days} روز مانده)\n"
                if end and as_utc(end) > utcnow() else (f"⛔ اشتراک منقضی از {fmt_date(end)}\n" if end else "اشتراک فعال ندارید.\n"))
    lines = [f"<b>📦 بسته‌های اعتبار ساخت برنامه</b>\n👛 موجودی کیف پول شما: <b>{money(bal)}</b> تومان\nاشتراک: {sub_line}",
             "با خرید هر بسته، اعتبارها بلافاصله پس از تأیید پرداخت اضافه می‌شوند. "
             "بخشی از مبلغ (یا همه‌ی آن) از کیف پول کسر می‌شود."]
    rows = [[btn(f"{p.title} — {money(p.price)} تومان ({p.credits} اعتبار)", f"sub:pkg:{p.id}")] for p in products]
    rows.append([btn("⬅️ بازگشت", "fin:h")])
    await show(target, "\n".join(lines), kb(rows))


@router.message(RoleFilter(Role.COACH), F.text == M.C_WALLET)
async def wallet_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _home(message, session, auth)


@router.callback_query(F.data == "fin:h")
async def fin_home(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _home(cb, session, auth)


@router.callback_query(F.data == "fin:w")
async def fin_wallet(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    if await current_coach(session, auth) is None:
        await cb.answer("این بخش برای مربیان است.", show_alert=True)
        return
    await _wallet_screen(cb, session, auth)


@router.callback_query(F.data == "fin:r")
async def fin_referral(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    if await current_coach(session, auth) is None:
        await cb.answer("این بخش برای مربیان است.", show_alert=True)
        return
    await _referral_screen(cb, session, auth)


@router.callback_query(F.data == "fin:p")
async def fin_packages(cb: CallbackQuery, session: AsyncSession, settings, auth: AuthContext):
    await _packages_screen(cb, session, settings, auth)


def build_router() -> Router:
    return reusable(router)
