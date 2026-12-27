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
    group: str  # payment | limits
    default: object
    lo: int = 0
    hi: int = 10**12
    hint: str = ""


DEFS: dict[str, SettingDef] = {d.key: d for d in [
    SettingDef("card_number", "شماره کارت", "str", "payment", "",
               hint="۱۶ رقم؛ برای خالی‌کردن «-» بفرستید"),
    SettingDef("card_owner", "نام صاحب کارت", "str", "payment", "",
               hint="برای خالی‌کردن «-» بفرستید"),
    SettingDef("invoice_minutes", "مدت اعتبار فاکتور (دقیقه)", "int", "payment", 60, 5, 1440),
    SettingDef("demo_credits", "اعتبار آزمایشی برای مربی دمو", "int", "limits", 5, 0, 1000),
    SettingDef("max_upload_mb", "حداکثر حجم هر فایل (MB، سقف تلگرام ۲۰)", "int", "limits", 20, 1, 20),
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
