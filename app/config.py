"""تنظیمات برنامه.

همه‌ی مقادیر از متغیرهای محیطی (یا فایل .env) خوانده می‌شوند.
هیچ رمز یا توکنی نباید داخل کد نوشته شود.
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_TOKEN_PATTERN = re.compile(r"^\d{5,}:[A-Za-z0-9_-]{30,}$")
_VALID_ENVS = {"development", "production", "test"}


class ConfigError(Exception):
    """وقتی تنظیمات ضروری ناقص یا نامعتبر باشند."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # SecretStr باعث می‌شود توکن به‌طور اتفاقی در لاگ یا print نمایش داده نشود.
    bot_token: SecretStr = Field(default=SecretStr(""), alias="BOT_TOKEN")
    # به‌صورت متن خام نگه‌داری می‌شود و با ویژگی admin_ids به عدد تبدیل می‌شود.
    admin_ids_raw: str = Field(default="", alias="ADMIN_IDS")
    database_url: str = Field(
        default="sqlite+aiosqlite:///./fitcoach.db", alias="DATABASE_URL"
    )
    app_env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    storage_root: Path = Field(default=Path("storage"), alias="STORAGE_ROOT")
    auto_migrate: bool = Field(default=False, alias="AUTO_MIGRATE")

    # --- پیش‌فرض تنظیمات قابل‌ویرایش (ادمین می‌تواند داخل ربات تغییر دهد) ---
    # قیمت‌ها به تومان. مقدار زیر فقط جایگزین موقت است؛ قیمت واقعی را تنظیم کنید.
    price_monthly: int = Field(default=300000, alias="PRICE_MONTHLY")
    price_yearly: int = Field(default=3000000, alias="PRICE_YEARLY")
    price_credits_5: int = Field(default=100000, alias="PRICE_CREDITS_5")
    price_credits_10: int = Field(default=150000, alias="PRICE_CREDITS_10")
    price_credits_15: int = Field(default=180000, alias="PRICE_CREDITS_15")
    price_credits_20: int = Field(default=500000, alias="PRICE_CREDITS_20")  # قدیمی؛ فقط سازگاری
    card_number: str = Field(default="", alias="CARD_NUMBER")
    card_owner: str = Field(default="", alias="CARD_OWNER")
    payment_simulation: bool = Field(default=False, alias="PAYMENT_SIMULATION")
    invoice_minutes: int = Field(default=60, alias="INVOICE_MINUTES")
    trial_days: int = Field(default=0, alias="TRIAL_DAYS")
    demo_credits: int = Field(default=5, alias="DEMO_CREDITS")
    # محدودیت‌های استفاده‌ی منصفانه (تعداد ورزشکار نامحدود است)
    storage_quota_mb: int = Field(default=500, alias="STORAGE_QUOTA_MB")
    max_upload_mb: int = Field(default=20, alias="MAX_UPLOAD_MB")
    max_exercises_per_coach: int = Field(default=2000, alias="MAX_EXERCISES_PER_COACH")
    receipt_retention_days: int = Field(default=90, alias="RECEIPT_RETENTION_DAYS")
    # کتابخانه‌ی پیش‌فرض حرکات (snapshot داخل پروژه). false = فقط حرکات دستیِ ادمین.
    default_library_enabled: bool = Field(default=True, alias="DEFAULT_LIBRARY_ENABLED")
    # ذخیره‌ی محلیِ GIFهای پیش‌فرض در پس‌زمینه (false = همیشه از آدرس ثابتِ GitHub ارسال می‌شود)
    library_mirror_gifs: bool = Field(default=True, alias="LIBRARY_MIRROR_GIFS")

    # لینک عمومی GIF. خالی = خاموش. مثال: http://203.0.113.5:8080
    public_base_url: str = Field(default="", alias="PUBLIC_BASE_URL")
    public_port: int = Field(default=8080, ge=1, le=65535, alias="PUBLIC_PORT")

    @field_validator("public_base_url")
    @classmethod
    def _validate_public_url(cls, value: str) -> str:
        value = value.strip().rstrip("/")
        if value and not re.fullmatch(r"https?://(\[[0-9a-fA-F:]+\]|[A-Za-z0-9.-]+)(:\d{1,5})?", value):
            raise ValueError("PUBLIC_BASE_URL باید شبیه http://203.0.113.5:8080 باشد (بدون مسیر اضافه).")
        return value

    @field_validator("admin_ids_raw")
    @classmethod
    def _validate_admin_ids(cls, value: str) -> str:
        for token in re.split(r"[,\s]+", value.strip()):
            if token and not (token.isdigit() and int(token) > 0):
                raise ValueError(
                    "ADMIN_IDS باید فهرست شناسه‌های عددی تلگرام باشد، "
                    "مثلاً: 123456789,987654321"
                )
        return value

    @property
    def admin_ids(self) -> frozenset[int]:
        return frozenset(
            int(t) for t in re.split(r"[,\s]+", self.admin_ids_raw.strip()) if t
        )

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    def problems(self) -> list[str]:
        """فهرست مشکلات تنظیمات برای اجرای واقعی ربات."""
        found: list[str] = []
        token = self.bot_token.get_secret_value()
        if not token:
            found.append("BOT_TOKEN تنظیم نشده است.")
        elif not _TOKEN_PATTERN.match(token):
            found.append("BOT_TOKEN فرمت معتبر ندارد (باید شبیه 123456:ABC... باشد).")
        if not self.admin_ids:
            found.append("ADMIN_IDS خالی است؛ حداقل یک ادمین لازم است.")
        if self.app_env not in _VALID_ENVS:
            found.append(f"APP_ENV باید یکی از {sorted(_VALID_ENVS)} باشد.")
        if self.is_production and self.database_url.startswith("sqlite"):
            found.append("در حالت production باید از PostgreSQL استفاده شود، نه SQLite.")
        if self.is_production and self.payment_simulation:
            found.append("PAYMENT_SIMULATION باید در production خاموش باشد.")
        return found

    def ensure_valid(self) -> None:
        issues = self.problems()
        if issues:
            raise ConfigError("\n".join(f"- {i}" for i in issues))


@lru_cache
def get_settings() -> Settings:
    return Settings()
