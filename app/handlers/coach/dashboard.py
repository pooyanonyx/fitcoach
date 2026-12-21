from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.keyboards.menus import back_keyboard, menu_for_role
from app.bot.states import CoachStates
from app.database.models import Role
from app.handlers.coach import athletes, builder
from app.handlers.helpers import current_coach
from app.security.authorization import AuthContext
from app.utils.text import clean_text, esc

HELP = (
    "<b>راهنمای مربی</b>\n"
    "1) «افزودن ورزشکار»: کد/لینک دعوت بسازید و برای ورزشکار بفرستید.\n"
    "2) «ساخت برنامه مستقل (PDF / Excel)»: بدون ورزشکار؛ روزها و حرکات را بچینید و PDF/Excel بگیرید.\n"
    "   ابتدا نام برنامه، سپس حرکت‌ها؛ بعد از «تأیید و ذخیره» قالب خروجی را خودتان انتخاب می‌کنید.\n   «ساخت برنامه برای ورزشکار»: ورزشکار ثبت‌شده را انتخاب کنید و برنامه را در ربات منتشر کنید.\n"
    "3) «کتابخانه حرکات»: حرکت اختصاصی با GIF/MP4/لینک اضافه کنید.\n"
    "4) «برنامه‌های من»: مشاهده، ویرایش و خروجی PDF/Excel.\n"
    "5) «اشتراک من»: خرید و تمدید. با اشتراک منقضی، برنامه‌های قبلی قابل مشاهده و خروجی است ولی برنامه‌ی جدید نمی‌توان ساخت."
)


async def help_(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP)


async def account(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    await state.set_state(CoachStates.display_name)
    await message.answer(f"نام نمایشی فعلی: <b>{esc(coach.display_name or coach.user.full_name)}</b>\n"
                         "این نام به ورزشکاران و در خروجی‌ها نشان داده می‌شود. نام جدید را بفرستید:",
                         reply_markup=back_keyboard())


async def account_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    name = clean_text(message.text, 100)
    if len(name) < 2:
        await message.answer("نام خیلی کوتاه است.")
        return
    (await current_coach(session, auth)).display_name = name
    await state.clear()
    await message.answer("✅ ذخیره شد.", reply_markup=menu_for_role(Role.COACH))


def build_router() -> Router:
    router = Router(name="coach_dashboard")
    # فیلتر سطح روتر: حتی اگر کسی متن دکمه را دستی بفرستد، بدون نقش مناسب به اینجا نمی‌رسد.
    router.message.filter(RoleFilter(Role.COACH))
    router.callback_query.filter(RoleFilter(Role.COACH))
    router.message.register(help_, F.text == M.C_HELP)
    router.message.register(account, F.text == M.C_ACCOUNT)
    router.message.register(account_save, CoachStates.display_name, F.text)
    for sub in (athletes, builder):
        router.include_router(sub.build_router())
    return router
