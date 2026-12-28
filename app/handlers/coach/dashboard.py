from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.keyboards.menus import back_keyboard, menu_for_role
from app.database.models import Role
from app.handlers.coach import builder
from app.handlers.helpers import current_coach
from app.security.authorization import AuthContext
from app.utils.text import esc

HELP = (
    "<b>راهنمای مربی</b>\n"
    "1) «ساخت برنامه‌ی جدید»: نام برنامه را وارد کنید و حرکات را انتخاب کنید. هر برنامه مستقل است.\n"
    "2) بعد از «تأیید و ذخیره» قالب خروجی را خودتان انتخاب می‌کنید. هزینه‌ی ساخت و ویرایش برنامه طبق "
    "تنظیم پنل مدیریت است و پیش از ثبت نمایش داده می‌شود.\n"
    "3) «کتابخانه حرکات»: حرکات و آموزش‌ها را ببینید.\n"
    "4) «برنامه‌های من»: مشاهده، ویرایش، کپی، لینک پویا و خروجی PDF/Excel/TXT.\n"
    "5) «کیف پول و معرفی»: موجودی کیف پول، بسته‌های اعتبار و کد معرف با پاداش پلکانی.\n"
    "6) «اشتراک من»: خرید و تمدید (پرداخت کامل یا بخشی با کیف پول). با اشتراک منقضی، برنامه‌های قبلی قابل مشاهده "
    "و خروجی است ولی برنامه‌ی جدید نمی‌توان ساخت."
)


async def help_(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP)


async def account(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await message.answer(
        "صفحه‌های عمومی FitCoach با برند و اطلاعات تماس رسمی FitCoach نمایش داده می‌شوند و قابل تغییر توسط مربی نیستند. "
        "کد شخصی و اشتراک خود را از Mini App ببینید.",
        reply_markup=back_keyboard())


def build_router() -> Router:
    router = Router(name="coach_dashboard")
    # فیلتر سطح روتر: حتی اگر کسی متن دکمه را دستی بفرستد، بدون نقش مناسب به اینجا نمی‌رسد.
    router.message.filter(RoleFilter(Role.COACH))
    router.callback_query.filter(RoleFilter(Role.COACH))
    router.message.register(help_, F.text == M.C_HELP)
    router.message.register(account, F.text == M.C_ACCOUNT)
    router.include_router(builder.build_router())
    return router
