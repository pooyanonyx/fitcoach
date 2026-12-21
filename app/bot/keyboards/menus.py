from __future__ import annotations

from aiogram.types import ReplyKeyboardMarkup, ReplyKeyboardRemove
from aiogram.utils.keyboard import ReplyKeyboardBuilder

from app.database.models import Role

ADMIN_MENU = [
    "مدیریت مربیان", "ساخت کد فعال‌سازی", "کدهای فعال‌سازی", "درخواست‌های پرداخت",
    "مدیریت اشتراک‌ها", "مدیریت حرکات", "تنظیمات پرداخت", "آمار سیستم",
    "گزارش عملیات", "تنظیمات ربات",
]
COACH_MENU = [
    "افزودن ورزشکار", "ورزشکاران من", "ساخت برنامه مستقل (PDF / Excel)", "ساخت برنامه برای ورزشکار",
    "برنامه‌های من",
    "کتابخانه حرکات", "خروجی PDF و Excel", "اشتراک من", "راهنما", "تنظیمات حساب",
]
ATHLETE_MENU = [
    "برنامه تمرینی من", "روزهای تمرین", "مشاهده حرکات", "اطلاعات مربی", "راهنما",
]

MENUS: dict[Role, list[str]] = {
    Role.ADMIN: ADMIN_MENU,
    Role.COACH: COACH_MENU,
    Role.ATHLETE: ATHLETE_MENU,
}


def menu_for_role(role: Role | None) -> ReplyKeyboardMarkup | ReplyKeyboardRemove:
    if role is None:
        return ReplyKeyboardRemove()
    builder = ReplyKeyboardBuilder()
    for text in MENUS[role]:
        builder.button(text=text)
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True)


# نام‌های ثابت دکمه‌های منو (از همان فهرست‌ها گرفته می‌شود تا نویسه‌ها دقیقاً یکی باشند)
(A_COACHES, A_NEWCODE, A_CODES, A_PAYMENTS, A_SUBS, A_LIBRARY, A_PAYSET, A_STATS, A_AUDIT, A_SETTINGS) = ADMIN_MENU
(C_ADD_ATHLETE, C_ATHLETES, C_BUILD_STANDALONE, C_BUILD_ATHLETE, C_PROGRAMS, C_LIBRARY, C_EXPORT, C_SUB, C_HELP, C_ACCOUNT) = COACH_MENU
(T_PROGRAM, T_DAYS, T_EXERCISES, T_COACH, T_HELP) = ATHLETE_MENU
