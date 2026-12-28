from __future__ import annotations

from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.enums import Role
from app.utils.dates import utcnow


class User(Base):
    """هر حساب تلگرام یک ردیف دارد. شناسه تلگرام یکتا است."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, unique=True, index=True)
    # None یعنی هنوز فعال نشده (کد فعال‌سازی/دعوت وارد نکرده)
    role: Mapped[Role | None] = mapped_column(
        Enum(Role, native_enum=False, length=16), nullable=True
    )
    full_name: Mapped[str | None] = mapped_column(String(200))
    username: Mapped[str | None] = mapped_column(String(64))
    # کد شخصی دائمی هر کاربر؛ هم شناسه‌ی عمومی و هم کد معرف است.
    personal_code: Mapped[str | None] = mapped_column(String(24), unique=True, index=True)
    # کد معرف فعال ذخیره‌شده برای خریدهای آینده (سبک Supercell Creator Code).
    active_referral_code: Mapped[str | None] = mapped_column(String(24), nullable=True, index=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class Coach(Base):
    __tablename__ = "coaches"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    display_name: Mapped[str | None] = mapped_column(String(100))
    # برندینگ صفحه‌ی عمومی برنامه: لوگو، راه‌های تماس و رنگ انتخابی از پالت FitCoach.
    logo_path: Mapped[str | None] = mapped_column(String(300))
    contact_phone: Mapped[str | None] = mapped_column(String(32))
    contact_telegram: Mapped[str | None] = mapped_column(String(64))
    contact_instagram: Mapped[str | None] = mapped_column(String(64))
    brand_color: Mapped[str] = mapped_column(String(16), default="teal", server_default="teal")
    referral_code: Mapped[str | None] = mapped_column(String(24), unique=True, index=True)
    # دوره‌ی آزمایشی سه‌روزه‌ی دعوت ادمین؛ پس از خرید اشتراک، demo_expires_at پاک می‌شود.
    demo_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    demo_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    demo_cleaned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    demo_converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(lazy="joined")


class Athlete(Base):
    __tablename__ = "athletes"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User] = relationship(lazy="joined")


class CoachAthlete(Base):
    """رابطه‌ی مربی و ورزشکار. هر ورزشکار فقط یک مربی دارد (athlete_id یکتا)."""

    __tablename__ = "coach_athletes"
    __table_args__ = (UniqueConstraint("athlete_id", name="uq_coach_athletes_athlete_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    athlete_id: Mapped[int] = mapped_column(ForeignKey("athletes.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
