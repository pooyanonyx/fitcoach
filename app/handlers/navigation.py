"""ناوبری متمرکز ربات: Reply Keyboard کوچک + منوهای Inline Keyboard.

دکمه‌های Reply فقط دسته‌های عمومی‌اند (حداکثر ۶). جزئیات هر دسته با Inline
Keyboards نمایش داده می‌شود. همه‌ی قابلیت‌های قبلی از همین سلسله‌مراتب در دسترس‌اند.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.states import CoachStates, UserStates
from app.config import Settings
from app.database.models import Role, User
from app.handlers.helpers import btn, current_coach, kb, reusable, show
from app.security.authorization import AuthContext
from app.services import credit_service, referral_service as refs, subscription_service as subs
from app.services import settings_service as cfg, ticket_service as tickets, wallet_service as wallet
from app.utils.dates import fmt_date, utcnow
from app.utils.text import esc

router = Router(name="navigation")

COACH_KEYS = {"plans": M.CAT_PLANS, "athletes": M.CAT_ATHLETES, "library": M.CAT_LIBRARY,
              "finance": M.CAT_FINANCE, "account": M.CAT_ACCOUNT, "support": M.SUPPORT}
ADMIN_KEYS = {"users": M.ADM_USERS, "pay": M.ADM_PAY, "products": M.ADM_PRODUCTS,
              "exercises": M.ADM_EXERCISES, "reports": M.ADM_REPORTS, "settings": M.ADM_SETTINGS}
ATHLETE_KEYS = {"program": M.T_PROGRAM, "days": M.T_DAYS, "exercises": M.T_EXERCISES,
                "coach": M.T_COACH, "help": M.T_HELP, "support": M.SUPPORT}


def main_menu_kb(role: Role | None, active: bool = True) -> InlineKeyboardMarkup | None:
    """Inline main menu for the role. Only categories of that role are shown."""
    if not active:
        return None
    if role == Role.COACH:
        items = [("📋 برنامه‌ها", "plans"), ("👥 ورزشکاران من", "athletes"),
                 ("📚 کتابخانه حرکات", "library"), ("💼 مالی و اشتراک", "finance"),
                 ("👤 حساب کاربری", "account"), ("🎫 پشتیبانی", "support")]
    elif role == Role.ADMIN:
        items = [("👥 کاربران و دسترسی", "users"), ("💳 پرداخت‌ها و مالی", "pay"),
                 ("📦 محصولات و تخفیف", "products"), ("📚 حرکات", "exercises"),
                 ("📊 گزارش و تیکت", "reports"), ("⚙️ تنظیمات", "settings")]
    elif role == Role.ATHLETE:
        items = [("برنامه تمرینی من", "program"), ("روزهای تمرین", "days"),
                 ("مشاهده حرکات", "exercises"), ("اطلاعات مربی", "coach"),
                 ("راهنما", "help"), ("🎫 پشتیبانی", "support")]
    else:
        items = [("🛒 خرید اشتراک", "buy"), ("🧾 فاکتورهای من", "invoices"),
                 ("🔑 وارد کردن کد", "code"), ("🎫 پشتیبانی", "support")]
    rows = [[btn(items[i][0], f"nv:c:{items[i][1]}"), btn(items[i + 1][0], f"nv:c:{items[i + 1][1]}")]
            for i in range(0, len(items), 2)]
    return kb(rows)


def _home_row() -> list:
    return [btn("🏠 منوی اصلی", "nv:home")]


def _submenu_rows(key: str) -> tuple[str, list] | None:
    if key == "plans":
        return ("<b>📋 برنامه‌ها</b>\nچه کاری انجام شود؟", [
            [btn("📋 برنامه‌های من", "prg:m:0:0")],
            [btn("➕ ساخت برنامه‌ی مستقل", "bld:standalone")],
            [btn("🏋️ ساخت برنامه برای ورزشکار", "bld:pick:0")],
            [btn("📤 خروجی PDF / Excel", "prg:m:0:0")],
            _home_row(),
        ])
    if key == "athletes":
        return ("<b>👥 ورزشکاران من</b>\nورزشکاران، دعوت‌نامه‌ها و ساخت برنامه:", [
            [btn("📋 فهرست ورزشکاران", "ath:l:0"), btn("🎟 کدهای دعوت", "ath:inv:0")],
            [btn("🏋️ ساخت برنامه برای ورزشکار", "bld:pick:0")],
            _home_row(),
        ])
    if key == "finance":
        return ("<b>💼 مالی و اشتراک</b>\nاشتراک، کیف پول، بسته‌های اعتبار و کد شخصی:", [
            [btn("💳 اشتراک من", "sub:menu"), btn("🧾 فاکتورهای من", "sub:list")],
            [btn("👛 کیف پول", "fin:w"), btn("🎁 کد معرف و کد شخصی", "fin:r")],
            [btn("📦 بسته‌های اعتبار", "fin:p")],
            _home_row(),
        ])
    if key == "account":
        return ("<b>👤 حساب کاربری</b>", [
            [btn("🪪 کد شخصی و نام نمایشی", "acc:show"), btn("ℹ️ راهنما", "nv:help")],
            _home_row(),
        ])
    if key == "users":
        return ("<b>👥 کاربران و دسترسی</b>\nمدیریت مربیان، ورزشکاران و کاربران فعال‌نشده:", [
            [btn("👨‍🏫 مربیان", "adm:cl:0"), btn("🏋️ ورزشکاران", "adm:ul:a:0")],
            [btn("👤 فعال‌نشده‌ها", "adm:ul:n:0"), btn("🔍 جستجو با کد شخصی", "adm:us")],
            [btn("➕ ساخت کد دعوت مربی (۳ روز آزمایشی)", "adm:kn")],
            [btn("🔑 کدهای فعال‌سازی", "adm:kl:0")],
            _home_row(),
        ])
    if key == "pay":
        return ("<b>💳 پرداخت‌ها و مالی</b>", [
            [btn("🧾 رسیدهای در انتظار", "adm:pl:0"), btn("📅 اشتراک‌ها", "adm:cs:0")],
            [btn("💼 امور مالی", "af:h"), btn("🎁 معرفی‌ها", "af:r:0")],
            [btn("👛 کیف پول مربیان", "af:w:0"), btn("🎟 کدهای تخفیف", "af:dc:list:0")],
            _home_row(),
        ])
    if key == "products":
        return ("<b>📦 محصولات و تخفیف</b>\nاشتراک‌ها و بسته‌های اعتبار در هر دو رابط یکی هستند:", [
            [btn("📦 فهرست و مدیریت محصولات", "af:p"), btn("➕ محصول جدید", "af:pn")],
            [btn("⚙️ تنظیمات پرداخت", "adm:pg"), btn("🎟 کدهای تخفیف", "af:dc:list:0")],
            _home_row(),
        ])
    if key == "reports":
        return ("<b>📊 گزارش و تیکت</b>", [
            [btn("📈 آمار سیستم", "adm:stats"), btn("📜 گزارش عملیات", "adm:audit")],
            [btn("🎫 تیکت‌های باز", "tk:list")],
            _home_row(),
        ])
    if key == "settings":
        return ("<b>⚙️ تنظیمات</b>", [
            [btn("🔧 تنظیمات ربات و محدودیت‌ها", "adm:sg"), btn("💳 تنظیمات پرداخت", "adm:pg")],
            [btn("📦 محصولات", "af:p")],
            _home_row(),
        ])
    return None


async def _render_category(target, key: str, session: AsyncSession, auth: AuthContext,
                           state: FSMContext, settings: Settings, role: Role | None) -> None:
    if key == "support":
        from app.handlers import support
        if role == Role.ADMIN:
            rows = await tickets.open_list(session)
            buttons = []
            for t in rows[:30]:
                u = await session.get(User, t.user_id)
                name = (u.full_name if u else None) or str(t.user_id)
                buttons.append([btn(f"#{t.id} | {name}", f"tk:v:{t.id}")])
            buttons.append(_home_row())
            await show(target, f"<b>🎫 تیکت‌های باز</b> ({len(rows)})" if rows else "✅ تیکت بازی وجود ندارد.",
                       kb(buttons))
        else:
            msg = target.message if isinstance(target, CallbackQuery) else target
            import inspect
            if inspect.iscoroutinefunction(support._ask):
                await support._ask(msg, session, auth, state)
        return
    if key == "library":
        from app.handlers import library
        await library._home(target, None)
        return
    if key == "exercises" and role == Role.ADMIN:
        from app.handlers.admin import exercises as ax
        await ax._home(target, session, auth=auth)
        return
    if key == "buy":
        from app.handlers.coach import subscription as sub
        text, markup = await sub._sub_menu_payload(session, auth, settings)
        await show(target, text, markup)
        return
    if key == "invoices":
        from app.handlers.coach import subscription as sub
        await sub._invoice_list(target, session, auth)
        return
    if key == "code":
        msg = target.message if isinstance(target, CallbackQuery) else target
        await state.set_state(UserStates.code)
        await msg.answer("🔑 کد فعال‌سازی یا دعوت را بفرستید:", reply_markup=M.back_keyboard())
        return
    if key in ("program", "days", "exercises", "coach", "help"):
        from app.handlers.athlete import dashboard as ath
        msg = target.message if isinstance(target, CallbackQuery) else target
        if key == "program":
            await ath._program_home(target, session, await ath.current_athlete(session, auth))
        elif key == "days":
            await ath.days_menu(msg, session, auth, state)
        elif key == "exercises":
            await ath.exercises_menu(msg, session, auth, state)
        elif key == "coach":
            await ath.coach_info(msg, session, auth, state)
        else:
            await msg.answer(ath.HELP)
        return
    data = _submenu_rows(key)
    if data is None:
        await show(target, "این بخش در دسترس نیست.", main_menu_kb(role))
        return
    title, rows = data
    await show(target, title, kb(rows))


@router.message(RoleFilter(Role.COACH), F.text.in_(set(COACH_KEYS.values())))
async def coach_message(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                        settings: Settings):
    await state.clear()
    key = next((k for k, v in COACH_KEYS.items() if v == message.text), None)
    if key:
        await _render_category(message, key, session, auth, state, settings, Role.COACH)
    else:
        from app.handlers.common import unknown_message
        await unknown_message(message, Role.COACH, auth)


@router.message(RoleFilter(Role.ADMIN), F.text.in_(set(ADMIN_KEYS.values())))
async def admin_message(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                        settings: Settings):
    await state.clear()
    key = next((k for k, v in ADMIN_KEYS.items() if v == message.text), None)
    if key:
        await _render_category(message, key, session, auth, state, settings, Role.ADMIN)
    else:
        from app.handlers.common import unknown_message
        await unknown_message(message, Role.ADMIN, auth)


@router.message(RoleFilter(Role.ATHLETE), F.text.in_(set(ATHLETE_KEYS.values())))
async def athlete_message(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                          settings: Settings):
    await state.clear()
    key = next((k for k, v in ATHLETE_KEYS.items() if v == message.text), None)
    if key:
        await _render_category(message, key, session, auth, state, settings, Role.ATHLETE)
    else:
        from app.handlers.common import unknown_message
        await unknown_message(message, Role.ATHLETE, auth)


@router.message(F.text == M.V_BUY)
async def visitor_buy(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext, settings: Settings):
    await state.clear()
    await _render_category(message, "buy", session, auth, state, settings, None)


@router.callback_query(F.data.startswith("nv:c:"))
async def category_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext,
                      settings: Settings):
    key = cb.data.split(":", 2)[2]
    await state.clear()
    await _render_category(cb, key, session, auth, state, settings, auth.role)
    await cb.answer()


@router.callback_query(F.data == "nv:home")
async def home_cb(cb: CallbackQuery, state: FSMContext, auth: AuthContext):
    await state.clear()
    await show(cb, "<b>🏠 منوی اصلی</b>\nیکی از دسته‌ها را انتخاب کنید:", main_menu_kb(auth.role, auth.is_active))


@router.callback_query(F.data == "nv:cancel")
async def cancel_cb(cb: CallbackQuery, state: FSMContext, auth: AuthContext):
    await state.clear()
    await show(cb, "عملیات لغو شد. داده‌ای ذخیره یا اعتباری مصرف نشد.",
               main_menu_kb(auth.role, auth.is_active), toast="لغو شد.")


@router.callback_query(F.data == "nv:help")
async def help_cb(cb: CallbackQuery, state: FSMContext, auth: AuthContext):
    await state.clear()
    from app.handlers.coach.dashboard import HELP
    await show(cb, HELP, kb([_home_row()]))


@router.callback_query(RoleFilter(Role.COACH), F.data == "acc:show")
async def account_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    code = await refs.get_or_create_code(session, coach)
    end = await subs.active_until(session, coach.id)
    demo = ""
    if coach.demo_expires_at is not None and coach.demo_converted_at is None and coach.demo_started_at is not None:
        if end and end > utcnow():
            demo = f"\n🎁 دوره‌ی آزمایشی فعال تا <b>{fmt_date(coach.demo_expires_at, True)}</b>"
        else:
            demo = "\n⌛ دوره‌ی آزمایشی به پایان رسیده است."
    bal = await wallet.balance(session, coach.id)
    text = (f"<b>👤 حساب کاربری</b>\nنام نمایشی: <b>{esc(coach.display_name or coach.user.full_name)}</b>"
            f"\n🪪 کد شخصی دائمی (کد معرف): <code>{code}</code>"
            f"\n👛 موجودی کیف پول: <b>{bal:,}</b> تومان{demo}"
            f"\n{esc(await credit_service.summary(session, coach.id))}")
    await show(cb, text, kb([[btn("✏️ تغییر نام نمایشی", "acc:name")],
                             [btn("⬅️ بازگشت", "nv:c:account"), _home_row()]]))


@router.callback_query(RoleFilter(Role.COACH), F.data == "acc:name")
async def account_name_cb(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CoachStates.display_name)
    await show(cb, "نام نمایشی جدید را بفرستید:", kb([[btn("❌ انصراف", "nv:cancel")]]))


def build_router() -> Router:
    return reusable(router)
