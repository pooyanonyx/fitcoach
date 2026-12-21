"""دستور /start و پاسخ به پیام‌ها/دکمه‌های نامعتبر برای همه‌ی نقش‌ها."""
from __future__ import annotations

import re
from urllib.parse import quote

from aiogram import Bot, F, Router
from aiogram.filters import BaseFilter, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards.menus import menu_for_role
from app.config import Settings
from app.database.models import Coach, Role, User
from app.security.authorization import AuthContext
from app.services import code_service, exercise_service as es, public_links, settings_service as cfg
from app.services.notification_service import safe_send, send_exercise_media
from app.services.storage import LocalStorage
from app.utils.text import esc

WELCOME = {
    Role.ADMIN: "سلام ادمین عزیز 👋\nبه پنل مدیریت FitCoach خوش آمدید.",
    Role.COACH: "سلام مربی عزیز 👋\nبه FitCoach خوش آمدید.",
    Role.ATHLETE: "سلام 👋\nبه FitCoach خوش آمدید. برنامه‌ی تمرینی شما اینجا در دسترس است.",
}
NOT_ACTIVATED = (
    "حساب شما هنوز فعال نشده است.\n"
    "برای شروع، کد فعال‌سازی را از مدیر یا کد دعوت را از مربی خود دریافت کنید."
)
INACTIVE = "حساب شما غیرفعال شده است. برای پیگیری با پشتیبانی تماس بگیرید."
UNKNOWN_MESSAGE = "این پیام قابل‌تشخیص نبود. لطفاً از دکمه‌های منو استفاده کنید."


def _no_role_text(auth: AuthContext) -> str:
    return NOT_ACTIVATED if auth.is_active else INACTIVE


class NoRoleFilter(BaseFilter):
    async def __call__(self, event, role: Role | None = None, auth: AuthContext | None = None) -> bool:
        return role is None and auth is not None and auth.is_active


async def try_redeem(message: Message, session: AsyncSession, user: User, raw: str,
                     settings: Settings, bot: Bot) -> None:
    trial = await cfg.get_value(session, settings, "trial_days")
    try:
        new_role, coach_id = await code_service.redeem(
            session, user, raw, admin_ids=settings.admin_ids, trial_days=trial)
    except code_service.CodeError as exc:
        await message.answer(f"❌ {esc(str(exc))}")
        return
    await message.answer(WELCOME[new_role] + "\n✅ حساب شما فعال شد.", reply_markup=menu_for_role(new_role))
    if new_role == Role.ATHLETE and coach_id:
        coach = await session.get(Coach, coach_id)
        await safe_send(bot, coach.user.telegram_id, f"🎉 ورزشکار جدید به شما پیوست: {esc(user.full_name)}")


async def code_entry(message: Message, session: AsyncSession, current_user: User,
                     settings: Settings, bot: Bot) -> None:
    """کاربر فعال‌نشده هر متنی بفرستد، به‌عنوان کد فعال‌سازی/دعوت بررسی می‌شود."""
    await try_redeem(message, session, current_user, message.text or "", settings, bot)


async def cmd_start(message: Message, command: CommandObject, state: FSMContext, session: AsyncSession,
                    current_user: User, role: Role | None, auth: AuthContext, settings: Settings,
                    bot: Bot, files: LocalStorage) -> None:
    await state.clear()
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
                                 reply_markup=menu_for_role(None))
            return
        await show_shared(message, session, bot, files, int(shared.group(1)), role)
        return
    if role is None and command.args and auth.is_active:
        await try_redeem(message, session, current_user, command.args, settings, bot)
        return
    if role is None:
        await message.answer(_no_role_text(auth), reply_markup=menu_for_role(None))
        return
    await message.answer(WELCOME[role], reply_markup=menu_for_role(role))


def _share_button(ex_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔗 اشتراک‌گذاری", callback_data=f"shr:{ex_id}")]])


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
    await message.answer("\n".join(lines)[:4000], reply_markup=_share_button(ex.id))
    if ex.has_media:
        await send_exercise_media(bot, files, message.chat.id, ex)


async def share(cb: CallbackQuery, session: AsyncSession, role: Role | None, bot: Bot) -> None:
    raw = cb.data.split(":")[1]
    ex = await es.get_central(session, int(raw)) if role and raw.isdigit() else None
    if ex is None:
        await cb.answer("این حرکت در دسترس نیست.", show_alert=True)
        return
    username = (await bot.me()).username
    if public_links.shareable(ex):
        link = await public_links.link_for(session, ex, username)   # عمومی: فقط همین GIF
    else:
        link = es.exercise_link(username, ex.id)
    url = f"https://t.me/share/url?url={quote(link)}&text={quote(ex.name)}"
    await cb.message.answer(f"لینک «{esc(ex.name)}»:\n{link}", reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="📤 ارسال به مخاطب", url=url)]]))
    await cb.answer()


async def unknown_message(message: Message, role: Role | None, auth: AuthContext) -> None:
    if role is None:
        await message.answer(_no_role_text(auth), reply_markup=menu_for_role(None))
        return
    await message.answer(UNKNOWN_MESSAGE, reply_markup=menu_for_role(role))


async def unknown_callback(callback: CallbackQuery) -> None:
    # دکمه‌ی قدیمی یا داده‌ی دست‌کاری‌شده: بدون خطا و بدون اجرای هیچ عملیاتی.
    await callback.answer("این دکمه دیگر معتبر نیست.", show_alert=True)


def build_router() -> Router:
    router = Router(name="common")
    router.message.register(cmd_start, CommandStart())
    router.callback_query.register(share, F.data.startswith("shr:"))
    router.message.register(code_entry, NoRoleFilter(), F.text, ~F.text.startswith("/"))
    return router


def build_fallback_router() -> Router:
    router = Router(name="fallback")
    router.message.register(unknown_message)
    router.callback_query.register(unknown_callback)
    return router
