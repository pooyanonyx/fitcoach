"""تنظیمات قابل‌ویرایش در زمان اجرا: مقدار DB اگر باشد، وگرنه پیش‌فرض از .env."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.database.models import AppSetting
from app.utils.text import en_digits


@dataclass(frozen=True)
class SettingDef:
    key: str
    label: str
    kind: str  # int | str | bool
    group: str  # payment | limits
    env_attr: str
    lo: int = 0
    hi: int = 10**12
    hint: str = ""


DEFS: dict[str, SettingDef] = {d.key: d for d in [
    SettingDef("price_monthly", "قیمت اشتراک ماهانه (تومان)", "int", "payment", "price_monthly", 0),
    SettingDef("price_yearly", "قیمت اشتراک سالانه (تومان)", "int", "payment", "price_yearly", 0),
    SettingDef("price_credits_5", "قیمت بسته ۵ اعتبار (تومان)", "int", "payment", "price_credits_5", 0),
    SettingDef("price_credits_10", "قیمت بسته ۱۰ اعتبار (تومان)", "int", "payment", "price_credits_10", 0),
    SettingDef("price_credits_15", "قیمت بسته ۱۵ اعتبار (تومان)", "int", "payment", "price_credits_15", 0),
    SettingDef("card_number", "شماره کارت", "str", "payment", "card_number",
               hint="۱۶ رقم؛ برای خالی‌کردن «-» بفرستید"),
    SettingDef("card_owner", "نام صاحب کارت", "str", "payment", "card_owner",
               hint="برای خالی‌کردن «-» بفرستید"),
    SettingDef("invoice_minutes", "مدت اعتبار فاکتور (دقیقه)", "int", "payment", "invoice_minutes", 5, 1440),
    SettingDef("payment_simulation", "حالت شبیه‌سازی پرداخت (فقط توسعه)", "bool", "payment", "payment_simulation"),
    SettingDef("trial_days", "روز آزمایشی برای مربی جدید", "int", "limits", "trial_days", 0, 365),
    SettingDef("demo_credits", "اعتبار آزمایشی برای مربی دمو", "int", "limits", "demo_credits", 0, 1000),
    SettingDef("max_upload_mb", "حداکثر حجم هر فایل (MB، سقف تلگرام ۲۰)", "int", "limits", "max_upload_mb", 1, 20),
]}


async def get_value(session: AsyncSession, settings: Settings, key: str):
    d = DEFS[key]
    row = await session.get(AppSetting, key)
    raw = row.value if row else None
    if raw is None:
        return getattr(settings, d.env_attr)
    if d.kind == "int":
        return int(raw)
    if d.kind == "bool":
        return raw == "1"
    return raw


def parse_value(d: SettingDef, raw: str):
    """متن ورودی ادمین را اعتبارسنجی می‌کند. خطا = ValueError با پیام فارسی."""
    raw = (raw or "").strip()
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


PRODUCT_FOR_PRICE_KEY = {
    "price_monthly": "sub_monthly", "price_yearly": "sub_yearly",
    "price_credits_5": "credits_5", "price_credits_10": "credits_10", "price_credits_15": "credits_15",
}


async def set_value(session: AsyncSession, key: str, value) -> None:
    d = DEFS[key]
    text = ("1" if value else "0") if d.kind == "bool" else str(value)
    row = await session.get(AppSetting, key)
    if row:
        row.value = text
    else:
        session.add(AppSetting(key=key, value=text))
    await session.flush()
    code = PRODUCT_FOR_PRICE_KEY.get(key)
    if code:
        from app.database.models import Product
        p = (await session.execute(select(Product).where(Product.code == code))).scalar_one_or_none()
        if p is not None:
            p.price = int(value)
            await session.flush()


async def snapshot(session: AsyncSession, settings: Settings) -> dict:
    return {k: await get_value(session, settings, k) for k in DEFS}
