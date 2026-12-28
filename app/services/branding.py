"""Coach branding fields shared by the Mini App API and the public plan page."""
from __future__ import annotations

import re

from app.utils.text import clean_text

# Curated accents from the FitCoach palette. Keys are stored; CSS values stay server-side.
BRAND_COLORS: dict[str, dict[str, str]] = {
    "teal": {"label": "فیروزه‌ای", "main": "#0f766e", "dark": "#0b5f59", "soft": "#e6f4f2"},
    "blue": {"label": "آبی", "main": "#1d4ed8", "dark": "#1e40af", "soft": "#e3edfd"},
    "green": {"label": "سبز", "main": "#15803d", "dark": "#166534", "soft": "#e4f7ea"},
    "orange": {"label": "نارنجی", "main": "#9a3412", "dark": "#7c2d12", "soft": "#fef3d6"},
}
DEFAULT_COLOR = "teal"

_PHONE_OK = re.compile(r"^[0-9+\-\s()]{3,24}$")
_TG_USER = re.compile(r"^[A-Za-z0-9_]{3,32}$")
_IG_USER = re.compile(r"^[A-Za-z0-9._]{1,30}$")


def clean_phone(value: str | None) -> str | None:
    raw = " ".join(str(value or "").split())[:24]
    if not raw:
        return None
    if not _PHONE_OK.fullmatch(raw):
        raise ValueError("شماره تماس نامعتبر است.")
    return raw


def clean_telegram(value: str | None) -> str | None:
    raw = str(value or "").strip().lstrip("@")
    raw = re.sub(r"^https?://t\.me/", "", raw, flags=re.I).strip("/")
    if not raw:
        return None
    if not _TG_USER.fullmatch(raw):
        raise ValueError("نام کاربری تلگرام نامعتبر است.")
    return raw


def clean_instagram(value: str | None) -> str | None:
    raw = str(value or "").strip().lstrip("@")
    raw = re.sub(r"^https?://(www\.)?instagram\.com/", "", raw, flags=re.I).strip("/")
    if not raw:
        return None
    if not _IG_USER.fullmatch(raw):
        raise ValueError("نام کاربری اینستاگرام نامعتبر است.")
    return raw


def clean_color(value: str | None) -> str:
    key = str(value or DEFAULT_COLOR).strip().lower()
    if key not in BRAND_COLORS:
        raise ValueError("رنگ انتخابی نامعتبر است.")
    return key


def branding_dict(coach) -> dict:
    color = coach.brand_color if coach.brand_color in BRAND_COLORS else DEFAULT_COLOR
    return {
        "has_logo": bool(coach.logo_path),
        "contact_phone": coach.contact_phone or "",
        "contact_telegram": coach.contact_telegram or "",
        "contact_instagram": coach.contact_instagram or "",
        "brand_color": color,
        "colors": [{"key": k, "label": v["label"], "main": v["main"], "soft": v["soft"]}
                   for k, v in BRAND_COLORS.items()],
    }


def clean_display_name(value) -> str:
    name = clean_text(value or "", 100)
    if len(name) < 2:
        raise ValueError("نام نمایشی خیلی کوتاه است.")
    return name
