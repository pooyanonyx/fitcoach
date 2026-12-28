"""دستور /start و پاسخ به پیام‌ها/دکمه‌های نامعتبر برای همه‌ی نقش‌ها."""
from __future__ import annotations

import re
from urllib.parse import quote

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.menus import BACK, V_CODE, V_REF, back_keyboard, menu_for_role
from app.bot.states import UserStates
from app.config import Settings
from app.handlers.helpers import OPEN_APP_TEXT, answer_cb, app_kb
from app.database.models import Coach, Role, User
from app.security.authorization import INACTIVE, AuthContext
from app.services import code_service, exercise_service as es, public_links, referral_service as refs, settings_service as cfg
from app.services.notification_service import safe_send, send_exercise_media
from app.services.storage import LocalStorage
from app.utils.text import esc

WELCOME = {
    Role.ADMIN: "سلام ادمین عزیز 👋\nبه پنل مدیریت FitCoach خوش آمدید.",
    Role.COACH: "سلام مربی عزیز 👋\nبه FitCoach خوش آمدید.",
    Role.ATHLETE: "سلام 👋\nبه FitCoach خوش آمدید. برنامه‌ی تمرینی شما اینجا در دسترس است.",
}
NOT_ACTIVATED = (
    "سلام 👋 به FitCoach خوش آمدید.\n\n"
    "• مربی هستید؟ «🛒 خرید اشتراک» را بزنید؛ کدی لازم نیست.\n"
    "• سؤال دارید؟ از «🎫 پشتیبانی» به ادمین پیام بدهید."
)
UNKNOWN_MESSAGE = "این پیام قابل‌تشخیص نبود. لطفاً از دکمه‌های منو استفاده کنید."


def _no_role_text(auth: AuthContext) -> str:
    return NOT_ACTIVATED if auth.is_active else INACTIVE


class NoRoleFilter(BaseFilter):
    async def __call__(self, event, role: Role | None = None, auth: AuthContext | None = None) -> bool:
        return role is None and auth is not None and auth.is_active


async def try_redeem(message: Message, session: AsyncSession, user: User, raw: str,
                     settings: Settings, bot: Bot) -> None:
    try:
        new_role, coach_id = await code_service.redeem(
            session, user, raw, admin_ids=settings.admin_ids)
    except code_service.CodeError as exc:
        await message.answer(f"❌ {esc(str(exc))}")
        return
    extra = "\n✅ حساب شما فعال شد."
    if new_role == Role.COACH:
        coach = (await session.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
        if coach is not None and coach.demo_expires_at is not None:
            from app.utils.dates import fmt_date
            extra = (f"\n🎁 دوره‌ی آزمایشی ۳ روزه‌ی شما از همین حالا فعال شد و تا "
                     f"<b>{fmt_date(coach.demo_expires_at, True)}</b> اعتبار دارد.\n"
                     "همه‌ی امکانات مربی را می‌توانید امتحان کنید. اگر پیش از پایان دوره اشتراک بخرید، "
                     "حساب شما دائمی می‌شود و داده‌هایتان حفظ می‌شود.")
    await message.answer(WELCOME[new_role] + extra, reply_markup=menu_for_role(new_role))
    from app.handlers.navigation import main_menu_kb
    await message.answer("یکی از دسته‌ها را انتخاب کنید:",
                         reply_markup=main_menu_kb(new_role, app_url=settings.public_base_url))
    if new_role == Role.ATHLETE and coach_id:
        coach = await session.get(Coach, coach_id)
        await safe_send(bot, coach.user.telegram_id, f"🎉 ورزشکار جدید به شما پیوست: {esc(user.full_name)}")


async def code_entry(message: Message, session: AsyncSession, current_user: User,
                     settings: Settings, bot: Bot, auth: AuthContext) -> None:
    """متنی که شکل کد دارد مصرف می‌شود؛ بقیه‌ی متن‌ها راهنما می‌گیرند (نه خطای «کد نامعتبر»)."""
    if code_service.looks_like_code(message.text or ""):
        await try_redeem(message, session, current_user, message.text, settings, bot)
    else:
        await message.answer(NOT_ACTIVATED, reply_markup=menu_for_role(None))
        from app.handlers.navigation import main_menu_kb
        await message.answer("یکی از دسته‌ها را انتخاب کنید:",
                             reply_markup=main_menu_kb(None, True, settings.public_base_url))


async def code_ask(message: Message, state: FSMContext) -> None:
    await state.set_state(UserStates.code)
    await message.answer("🔑 کد فعال‌سازی یا دعوت را بفرستید:", reply_markup=back_keyboard())


async def code_submit(message: Message, state: FSMContext, session: AsyncSession, current_user: User,
                      settings: Settings, bot: Bot) -> None:
    await try_redeem(message, session, current_user, message.text or "", settings, bot)
    if current_user.role is not None:
        await state.clear()


async def open_app(message: Message, settings: Settings) -> None:
    markup = app_kb(settings.public_base_url)
    if markup is None:
        await message.answer("Mini App هنوز فعال نشده است.")
        return
    await message.answer("🏋️ Fit Coach را باز کنید:", reply_markup=markup)


async def go_home(message: Message, state: FSMContext, role: Role | None, auth: AuthContext,
                  settings: Settings) -> None:
    await state.clear()
    await message.answer("منوی اصلی:", reply_markup=menu_for_role(role, auth.is_active))
    from app.handlers.navigation import main_menu_kb
    if auth.is_active:
        await message.answer("یکی از دسته‌ها را انتخاب کنید:",
                             reply_markup=main_menu_kb(role, auth.is_active, settings.public_base_url))


async def go_home_cb(cb: CallbackQuery, state: FSMContext, role: Role | None, auth: AuthContext,
                     settings: Settings) -> None:
    await state.clear()
    await cb.message.answer("منوی اصلی:", reply_markup=menu_for_role(role, auth.is_active))
    from app.handlers.navigation import main_menu_kb
    if auth.is_active:
        await cb.message.answer("یکی از دسته‌ها را انتخاب کنید:",
                                reply_markup=main_menu_kb(role, auth.is_active, settings.public_base_url))
    await answer_cb(cb)


async def cmd_start(message: Message, command: CommandObject, state: FSMContext, session: AsyncSession,
                    current_user: User, role: Role | None, auth: AuthContext, settings: Settings,
                    bot: Bot, files: LocalStorage) -> None:
    await state.clear()
    ref_match = re.fullmatch(r"ref_([A-Za-z0-9]{4,24})", command.args or "")
    if ref_match:   # لینک کد معرف: فقط راهنما؛ کد هنگام خرید وارد و اعمال می‌شود (هیچ پاداشی ثبت نمی‌شود)
        code = ref_match.group(1)
        referrer = await refs.find_coach_by_code(session, code)
        if referrer is not None and referrer.user_id != current_user.id:
            try:
                await refs.save_active_code(session, current_user, code)
                await session.commit()
                saved = " کد به‌عنوان کد معرف فعال شما ذخیره شد."
            except refs.ReferralError:
                saved = ""
            await message.answer("🎁 کد معرف در لینک شما معتبر است." + saved + "\nکد را هنگام خرید در مرحله‌ی پرداخت وارد کنید؛ "
                                 "پاداش فقط پس از تأیید پرداخت به کیف پول هر دو طرف اضافه می‌شود.")
        else:
            await message.answer("⚠️ کد معرف معتبر نیست.")
        if role is None:
            await message.answer(NOT_ACTIVATED, reply_markup=menu_for_role(None))
            if auth.is_active:
                from app.handlers.navigation import main_menu_kb
                await message.answer("یکی از دسته‌ها را انتخاب کنید:",
                                     reply_markup=main_menu_kb(None, True, settings.public_base_url))
        return
    public = re.fullmatch(r"g_([A-Za-z0-9_-]{22})", command.args or "")
    if public:   # لینک عمومی: بدون ثبت‌نام و کد؛ فقط GIF و نام همان حرکت، بدون هیچ دکمه‌ای
        ex = await public_links.find(session, public.group(1))
        if ex is None:
            await message.answer("این لینک در دسترس نیست.")
        else:
            await send_exercise_media(bot, files, message.chat.id, ex, only="gif")
        return
    shared = re.fullmatch(r"ex_(\d{1,12})", command.args or "")
    if shared:   # پیش از بررسی کد: لینک حرکت هرگز «کد اشتباه» حساب نمی‌شود
        if role is None:
            await message.answer("این لینک مخصوص اعضای FitCoach است.\n" + _no_role_text(auth),
                                 reply_markup=menu_for_role(None, auth.is_active))
            return
        await show_shared(message, session, bot, files, int(shared.group(1)), role)
        return
    if role is None and command.args and auth.is_active:
        await try_redeem(message, session, current_user, command.args, settings, bot)
        return
    if role is None:
        await message.answer(_no_role_text(auth), reply_markup=menu_for_role(None, auth.is_active))
        if auth.is_active:
            from app.handlers.navigation import main_menu_kb
            await message.answer("یکی از دسته‌ها را انتخاب کنید:",
                                 reply_markup=main_menu_kb(None, True, settings.public_base_url))
        return
    await message.answer(WELCOME[role], reply_markup=menu_for_role(role))
    from app.handlers.navigation import main_menu_kb
    await message.answer("یکی از دسته‌ها را انتخاب کنید:",
                         reply_markup=main_menu_kb(role, app_url=settings.public_base_url))


async def show_shared(message: Message, session: AsyncSession, bot: Bot, files: LocalStorage,
                      ex_id: int, role: Role) -> None:
    """همیشه وضعیت فعلی: GIF جایگزین‌شده نمایش داده می‌شود و حرکت غیرفعال نه."""
    ex = await es.get_central(session, ex_id)
    if ex is None:
        await message.answer("این حرکت دیگر در دسترس نیست.", reply_markup=menu_for_role(role))
        return
    lines = [f"<b>{esc(ex.name)}</b>", f"گروه: {esc(ex.muscle_group)}"]
    if ex.equipment:
        lines.append(f"🧰 تجهیزات: {esc(es.equipment_text(ex))}")
    if es.is_persian(ex.instructions):
        lines.append("\n" + esc(ex.instructions))
    await message.answer("\n".join(lines)[:4000])
    if ex.has_media:
        await send_exercise_media(bot, files, message.chat.id, ex)


async def unknown_message(message: Message, role: Role | None, auth: AuthContext,
                          settings: Settings | None = None) -> None:
    if role is None:
        await message.answer(_no_role_text(auth), reply_markup=menu_for_role(None, auth.is_active))
    else:
        await message.answer(UNKNOWN_MESSAGE, reply_markup=menu_for_role(role))
    if settings is not None and auth.is_active:
        from app.handlers.navigation import main_menu_kb
        markup = main_menu_kb(role, True, settings.public_base_url)
        if markup is not None:
            await message.answer("یکی از دسته‌ها را انتخاب کنید:", reply_markup=markup)


async def unknown_callback(callback: CallbackQuery) -> None:
    # دکمه‌ی قدیمی یا داده‌ی دست‌کاری‌شده: بدون خطا و بدون اجرای هیچ عملیاتی.
    await answer_cb(callback, "این دکمه دیگر معتبر نیست.", show_alert=True)


def build_router() -> Router:
    router = Router(name="common")
    router.message.register(cmd_start, CommandStart())
    router.message.register(go_home, F.text == BACK)
    router.message.register(go_home, Command("cancel"))
    router.message.register(open_app, Command("app"))
    router.message.register(open_app, F.text == OPEN_APP_TEXT)
    router.callback_query.register(go_home_cb, F.data == "nav:home")
    return router


async def referral_ask(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("🎁 کد معرف را هنگام خرید و در مرحله‌ی پرداخت وارد کنید.\n"
                         "پس از تأیید پرداخت، شما ۱۰۰٬۰۰۰ تومان و معرف‌تان پاداش پلکانی می‌گیرد.\n"
                         "واردکردن کد به‌تنهایی هیچ پاداشی نمی‌سازد.", reply_markup=menu_for_role(None))


async def referral_submit(message: Message, state: FSMContext, session: AsyncSession, current_user: User) -> None:
    await state.clear()
    await message.answer("🎁 کد معرف فقط هنگام خرید قابل اعمال است؛ آن را در مرحله‌ی پرداخت وارد کنید.",
                         reply_markup=menu_for_role(None))


def build_code_router() -> Router:
    """بعد از روترهای منو ثبت می‌شود تا دکمه‌ها و رسید متنی به‌عنوان کد خوانده نشوند."""
    router = Router(name="codes")
    router.message.register(code_ask, NoRoleFilter(), F.text == V_CODE)
    router.message.register(code_submit, NoRoleFilter(), UserStates.code, F.text)
    router.message.register(referral_ask, NoRoleFilter(), F.text == V_REF)
    router.message.register(referral_submit, NoRoleFilter(), UserStates.referral, F.text)
    router.message.register(code_entry, NoRoleFilter(), StateFilter(None), F.text, ~F.text.startswith("/"))
    return router


def build_fallback_router() -> Router:
    router = Router(name="fallback")
    router.message.register(unknown_message)
    router.callback_query.register(unknown_callback)
    return router
