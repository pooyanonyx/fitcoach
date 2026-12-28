"""Runtime-editable business settings stored only in the database.

Product prices (subscriptions and credit packages) live in the `products` table.
This service owns non-price mutable settings such as card details and limits.
Code defaults are used only while a row has not been written yet.
"""
from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AppSetting
from app.utils.text import en_digits


@dataclass(frozen=True)
class SettingDef:
    key: str
    label: str
    kind: str  # int | str | bool
    group: str  # payment | limits | notifications | credits | contact
    default: object
    lo: int = 0
    hi: int = 10**12
    hint: str = ""
    unit: str = ""


DEFS: dict[str, SettingDef] = {d.key: d for d in [
    SettingDef("card_number", "شماره کارت", "str", "payment", "",
               hint="۱۶ رقم؛ برای خالی‌کردن «-» بفرستید"),
    SettingDef("card_owner", "نام صاحب کارت", "str", "payment", "",
               hint="برای خالی‌کردن «-» بفرستید"),
    SettingDef("invoice_minutes", "مدت اعتبار فاکتور (دقیقه)", "int", "payment", 60, 5, 1440, unit="دقیقه"),
    SettingDef("demo_credits", "اعتبار آزمایشی برای مربی دمو", "int", "limits", 5, 0, 1000, unit="اعتبار"),
    SettingDef("max_upload_mb", "حداکثر حجم هر فایل (MB، سقف تلگرام ۲۰)", "int", "limits", 20, 1, 20, unit="مگابایت"),
    # Configurable operation credit costs. 0 means free; regular plan defaults preserve the old behavior.
    SettingDef("cost_plan_create", "ساخت و ذخیره‌ی برنامه‌ی عادی", "int", "credits", 1, 0, 100,
               unit="اعتبار", hint="هزینه‌ی ساخت برنامه‌ی جدید عادی و تأیید پیش‌نویس/کپی برنامه. صفر یعنی رایگان."),
    SettingDef("cost_plan_edit", "ویرایش و ذخیره‌ی برنامه‌ی عادی", "int", "credits", 1, 0, 100,
               unit="اعتبار", hint="فقط پس از ذخیره‌ی موفق و واقعاً تغییریافته کسر می‌شود؛ لغو یا خطا رایگان است."),
    SettingDef("cost_cycle_create", "ساخت چرخه‌ی تمرینی جدید", "int", "credits", 1, 0, 100,
               unit="اعتبار", hint="یک بار برای کل چرخه؛ فازها، هفته‌ها و برنامه‌های داخل آن هزینه‌ی جدا ندارند."),
    SettingDef("cost_cycle_edit", "ویرایش و ذخیره‌ی چرخه‌ی تمرینی", "int", "credits", 1, 0, 100,
               unit="اعتبار", hint="فقط پس از ذخیره‌ی موفق چرخه‌ی موجود کسر می‌شود؛ تغییر نکردن یا لغو رایگان است."),
    SettingDef("cost_cycle_copy", "ساخت چرخه‌ی جدید از روی چرخه‌ی موجود", "int", "credits", 1, 0, 100,
               unit="اعتبار", hint="برای کپی کامل ساختار و برنامه‌های داخلی چرخه؛ برنامه‌های عادی مرجع دست نمی‌خورند."),
    # Automatic reminders and operational alerts. Admin can change intervals here or in the Mini App.
    SettingDef("notify_enabled", "اعلان‌های خودکار فعال", "bool", "notifications", True,
               hint="با خاموش‌کردن، یادآوری‌ها و هشدارهای سیستمی جدید ارسال نمی‌شوند."),
    SettingDef("notify_sub_days", "شروع یادآوری پایان اشتراک", "int", "notifications", 3, 1, 30,
               unit="روز قبل", hint="یادآوری اولیه چند روز قبل از پایان اشتراک ارسال شود؛ یادآوری نهایی ۱ روز قبل است."),
    SettingDef("notify_demo_hours", "یادآوری پایان دوره‌ی آزمایشی", "int", "notifications", 24, 1, 72,
               unit="ساعت قبل"),
    SettingDef("notify_invoice_expiry_min", "یادآوری پایان مهلت فاکتور", "int", "notifications", 10, 1, 120,
               unit="دقیقه قبل"),
    SettingDef("notify_invoice_review_min", "یادآوری بررسی رسید برای ادمین", "int", "notifications", 30, 5, 1440,
               unit="دقیقه پس از ارسال"),
    SettingDef("notify_ops_alert_hours", "فاصله هشدار خطای بکاپ و سیستم", "int", "notifications", 12, 1, 168,
               unit="ساعت", hint="از ارسال هشدار تکراری برای یک خطای پایدار جلوگیری می‌کند."),
    SettingDef("notify_retry_minutes", "فاصله تلاش دوباره برای اعلان ناموفق", "int", "notifications", 5, 1, 60,
               unit="دقیقه", hint="در صورت خطای موقت تلگرام، زمان انتظار هر تلاش دو برابر می‌شود."),
    # Official FitCoach contact details shown on all public pages. Managed centrally by admins only.
    SettingDef("official_phone", "شماره تماس رسمی FitCoach", "str", "contact", "09214435293",
               hint="شماره‌ی رسمی پشتیبانی که در همه‌ی صفحه‌های عمومی نمایش داده می‌شود؛ برای خالی‌کردن «-» بفرستید."),
    SettingDef("official_telegram", "نام کاربری تلگرام رسمی FitCoach", "str", "contact", "imfitcoach_bot",
               hint="نام کاربری بدون @؛ برای خالی‌کردن «-» بفرستید."),
    SettingDef("official_instagram", "نام کاربری اینستاگرام رسمی FitCoach", "str", "contact", "pooyanhz",
               hint="نام کاربری بدون @؛ برای خالی‌کردن «-» بفرستید."),
]}


def _coerce(d: SettingDef, raw):
    if d.kind == "int":
        return int(raw)
    if d.kind == "bool":
        return raw in (True, "1", 1)
    return str(raw or "")


async def get_value(session: AsyncSession, key: str):
    d = DEFS[key]
    row = await session.get(AppSetting, key)
    return d.default if row is None else _coerce(d, row.value)


def parse_value(d: SettingDef, raw: str):
    """Validate admin input. Raise ValueError with a Persian message on bad input."""
    raw = (raw or "").strip()
    if d.kind == "bool":
        return raw in (True, "1", 1, "true", "True", "on", "yes", "بله", "روشن")
    if d.kind == "int":
        s = en_digits(raw).replace(",", "").replace("،", "")
        if not s.isdigit() or not d.lo <= int(s) <= d.hi:
            raise ValueError(f"یک عدد بین {d.lo:,} و {d.hi:,} بفرستید.")
        return int(s)
    if d.key == "card_number":
        if raw == "-":
            return ""
        s = en_digits(raw).replace(" ", "").replace("-", "")
        if not (s.isdigit() and len(s) == 16):
            raise ValueError("شماره کارت باید ۱۶ رقم باشد.")
        return s
    if raw == "-":
        return ""
    if len(raw) > 100:
        raise ValueError("حداکثر ۱۰۰ نویسه.")
    return raw


async def set_value(session: AsyncSession, key: str, value) -> None:
    d = DEFS[key]
    text = ("1" if value else "0") if d.kind == "bool" else str(value)
    row = await session.get(AppSetting, key)
    if row:
        row.value = text
    else:
        session.add(AppSetting(key=key, value=text))
    await session.flush()


async def snapshot(session: AsyncSession) -> dict:
    return {k: await get_value(session, k) for k in DEFS}
