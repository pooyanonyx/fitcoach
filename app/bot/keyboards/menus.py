from __future__ import annotations

from aiogram.types import ReplyKeyboardMarkup, ReplyKeyboardRemove
from aiogram.utils.keyboard import ReplyKeyboardBuilder

from app.database.models import Role

ADMIN_MENU = [
    "مدیریت مربیان", "ساخت کد فعال‌سازی", "کدهای فعال‌سازی", "درخواست‌های پرداخت",
    "مدیریت اشتراک‌ها", "مدیریت حرکات", "تنظیمات پرداخت", "آمار سیستم",
    "گزارش عملیات", "تنظیمات ربات", "🎫 تیکت‌ها", "👥 کاربران", "💼 امور مالی", "🎟 کدهای تخفیف",
]
COACH_MENU = [
    "💼 کیف پول و معرفی", "ورزشکاران من", "ساخت برنامه مستقل (PDF / Excel)", "ساخت برنامه برای ورزشکار",
    "برنامه‌های من",
    "کتابخانه حرکات", "خروجی PDF و Excel", "اشتراک من", "راهنما", "تنظیمات حساب", "🎫 پشتیبانی",
]
ATHLETE_MENU = [
    "برنامه تمرینی من", "روزهای تمرین", "مشاهده حرکات", "اطلاعات مربی", "راهنما", "🎫 پشتیبانی",
]
# کاربری که هنوز فعال نشده است
VISITOR_MENU = ["⭐ خرید اشتراک مربی", "🧾 فاکتورهای من", "🎫 پشتیبانی", "🔑 وارد کردن کد", "🎁 کد معرف", "ℹ️ راهنمای خرید"]
BACK = "🔙 منوی اصلی"

MENUS: dict[Role, list[str]] = {
    Role.ADMIN: ADMIN_MENU,
    Role.COACH: COACH_MENU,
    Role.ATHLETE: ATHLETE_MENU,
}


def _reply(texts: list[str], *sizes: int) -> ReplyKeyboardMarkup:
    builder = ReplyKeyboardBuilder()
    for text in texts:
        builder.button(text=text)
    builder.adjust(*sizes)
    return builder.as_markup(resize_keyboard=True, is_persistent=True)


def menu_for_role(role: Role | None, active: bool = True) -> ReplyKeyboardMarkup | ReplyKeyboardRemove:
    if not active:
        return ReplyKeyboardRemove()
    if role is None:
        return _reply(VISITOR_MENU, 1, 2, 2)
    return _reply(MENUS[role], 2)


def back_keyboard() -> ReplyKeyboardMarkup:
    """هنگام انتظار برای ورودی کاربر."""
    return _reply([BACK], 1)


# نام‌های ثابت دکمه‌های منو (از همان فهرست‌ها گرفته می‌شود تا نویسه‌ها دقیقاً یکی باشند)
(A_COACHES, A_NEWCODE, A_CODES, A_PAYMENTS, A_SUBS, A_LIBRARY, A_PAYSET, A_STATS, A_AUDIT, A_SETTINGS, A_TICKETS, A_USERS, A_FINANCE, A_DISCOUNTS) = ADMIN_MENU
(C_WALLET, C_ATHLETES, C_BUILD_STANDALONE, C_BUILD_ATHLETE, C_PROGRAMS, C_LIBRARY, C_EXPORT, C_SUB, C_HELP, C_ACCOUNT, SUPPORT) = COACH_MENU
(T_PROGRAM, T_DAYS, T_EXERCISES, T_COACH, T_HELP, _) = ATHLETE_MENU
(V_BUY, V_INVOICES, _, V_CODE, V_REF, V_HELP) = VISITOR_MENU
