from __future__ import annotations

from aiogram.types import ReplyKeyboardMarkup, ReplyKeyboardRemove
from aiogram.utils.keyboard import ReplyKeyboardBuilder

from app.database.models import Role

# ---------------------------------------------------------------------------
# Permanent Reply Keyboards: at most six general-purpose buttons per role.
# Detailed actions live in Inline Keyboards (see app/handlers/navigation.py).
# ---------------------------------------------------------------------------
ADMIN_MENU = [
    "👥 کاربران و دسترسی", "💳 پرداخت‌ها و مالی", "📦 محصولات و تخفیف",
    "📚 حرکات", "📊 گزارش و تیکت", "⚙️ تنظیمات",
]
COACH_MENU = [
    "📋 برنامه‌ها", "📚 کتابخانه حرکات",
    "💼 مالی و اشتراک", "👤 حساب کاربری", "🎫 پشتیبانی",
]
ATHLETE_MENU = []
# کاربری که هنوز فعال نشده است
VISITOR_MENU = ["🛒 خرید اشتراک", "🧾 فاکتورهای من", "🔑 وارد کردن کد", "🎫 پشتیبانی"]
BACK = "🏠 منوی اصلی"

MENUS: dict[Role, list[str]] = {
    Role.ADMIN: ADMIN_MENU,
    Role.COACH: COACH_MENU,
    Role.ATHLETE: VISITOR_MENU,
}

# Category button names used by the navigation router.
CAT_PLANS, CAT_LIBRARY, CAT_FINANCE, CAT_ACCOUNT, SUPPORT = COACH_MENU
ADM_USERS, ADM_PAY, ADM_PRODUCTS, ADM_EXERCISES, ADM_REPORTS, ADM_SETTINGS = ADMIN_MENU
# Athlete menu removed; constants kept as None for backward compatibility.
T_PROGRAM = T_DAYS = T_EXERCISES = T_COACH = T_HELP = _SUP = None
(V_BUY, V_INVOICES, V_CODE, _VSUP) = VISITOR_MENU

# Legacy/internal action labels. They are not on the permanent keyboard anymore,
# but existing handlers keep working if the text is sent directly (old messages).
_LEGACY_ADMIN = [
    "مدیریت مربیان", "ساخت کد فعال‌سازی", "کدهای فعال‌سازی", "درخواست‌های پرداخت",
    "مدیریت اشتراک‌ها", "مدیریت حرکات", "تنظیمات پرداخت", "آمار سیستم",
    "گزارش عملیات", "تنظیمات ربات", "🎫 تیکت‌ها", "👥 کاربران", "💼 امور مالی", "🎟 کدهای تخفیف",
]
_LEGACY_COACH = [
    "💼 کیف پول و معرفی", "ورزشکاران من", "ساخت برنامه مستقل (PDF / Excel)", "ساخت برنامه برای ورزشکار",
    "برنامه‌های من", "کتابخانه حرکات", "خروجی PDF و Excel", "اشتراک من", "راهنما", "تنظیمات حساب", "🎫 پشتیبانی",
]
(A_COACHES, A_NEWCODE, A_CODES, A_PAYMENTS, A_SUBS, A_LIBRARY, A_PAYSET, A_STATS, A_AUDIT,
 A_SETTINGS, A_TICKETS, A_USERS, A_FINANCE, A_DISCOUNTS) = _LEGACY_ADMIN
(C_WALLET, C_ATHLETES, C_BUILD_STANDALONE, C_BUILD_ATHLETE, C_PROGRAMS, C_LIBRARY, C_EXPORT,
 C_SUB, C_HELP, C_ACCOUNT, _CSUP) = _LEGACY_COACH
V_REF = "🎁 کد معرف"
V_HELP = "ℹ️ راهنمای خرید"

ALL_CATEGORY_TEXTS = frozenset(ADMIN_MENU + COACH_MENU + [V_BUY])
ALL_MENU_TEXTS = frozenset(t for items in (*MENUS.values(), VISITOR_MENU, [BACK],
                                          _LEGACY_ADMIN, _LEGACY_COACH, [V_REF, V_HELP]) for t in items)


def _reply(texts: list[str], *sizes: int) -> ReplyKeyboardMarkup:
    """کیبورد Reply قابل جمع‌شدن: کاربر می‌تواند با کنترل تلگرام پنهانش کند و از دکمه‌ی
    کیبورد دوباره بازش کند. one_time_keyboard پس از انتخاب دکمه آن را جمع می‌کند،
    ولی گزینه‌های منو از طریق همان دکمه‌ی کیبورد در دسترس می‌مانند."""
    builder = ReplyKeyboardBuilder()
    for text in texts:
        builder.button(text=text)
    builder.adjust(*sizes)
    return builder.as_markup(resize_keyboard=True, is_persistent=False, one_time_keyboard=True)


def menu_for_role(role: Role | None, active: bool = True) -> ReplyKeyboardMarkup | ReplyKeyboardRemove:
    if not active:
        return ReplyKeyboardRemove()
    if role is None:
        return _reply(VISITOR_MENU, 2, 2)
    return _reply(MENUS[role], 2, 2, 2) if len(MENUS[role]) == 6 else _reply(MENUS[role], 2)


def back_keyboard() -> ReplyKeyboardMarkup:
    """هنگام انتظار برای ورودی کاربر."""
    return _reply([BACK], 1)
