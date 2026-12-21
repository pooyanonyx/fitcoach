from __future__ import annotations

import html
import re

_FA = "۰۱۲۳۴۵۶۷۸۹"
_AR = "٠١٢٣٤٥٦٧٨٩"
_TABLE = {ord(c): str(i) for i, c in enumerate(_FA)} | {ord(c): str(i) for i, c in enumerate(_AR)}


def en_digits(text: str | None) -> str:
    return "" if text is None else str(text).translate(_TABLE)


def esc(text) -> str:
    """فرار HTML برای متن کاربر (ربات با parse_mode=HTML کار می‌کند)."""
    return "" if text is None else html.escape(str(text), quote=False)


def money(amount) -> str:
    try:
        return f"{int(amount):,}"
    except (TypeError, ValueError):
        return "0"


def format_card(card: str) -> str:
    """بدون فاصله: در متن راست‌به‌چپ، گروه‌های فاصله‌دار برعکس چیده می‌شوند."""
    return re.sub(r"\D", "", en_digits(card))


def parse_int(raw: str, lo: int = 0, hi: int = 10**12) -> int | None:
    s = re.sub(r"[,،\s]", "", en_digits(raw))
    s = re.sub(r"(ریال|تومان)$", "", s)
    if not s.isdigit():
        return None
    n = int(s)
    return n if lo <= n <= hi else None


def clean_text(raw: str | None, max_len: int) -> str:
    return re.sub(r"\s+", " ", (raw or "")).strip()[:max_len]


def set_rep_text(sets, reps) -> str:
    """«3×12» / «3 ست» / «12 تکرار» / «» — فقط از مقادیر موجود؛ هیچ مقدار ساختگی اضافه نمی‌شود."""
    reps = (str(reps).strip() if reps is not None else "")
    if sets and reps:
        return f"{sets}×{reps}"
    if sets:
        return f"{sets} ست"
    return f"{reps} تکرار" if reps and reps.replace("-", "").replace("–", "").isdigit() else reps


def rest_text(rest) -> str:
    return f"{rest} ثانیه" if rest else ""
