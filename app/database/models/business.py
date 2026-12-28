from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    BigInteger, Boolean, Date, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base
from app.database.models.enums import (
    CodeKind, CodeStatus, InvoiceStatus, MediaType, Plan, ProgramStatus,
)
from app.utils.dates import utcnow


def _enum(e, length=24):
    return Enum(e, native_enum=False, length=length)


def _ts(**kw):
    return mapped_column(DateTime(timezone=True), default=utcnow, **kw)


class Product(Base):
    """محصول قابل فروش: اشتراک یا بسته‌ی اعتبار ساخت برنامه. قیمت/فعال‌بودن را ادمین مدیریت می‌کند."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    kind: Mapped[str] = mapped_column(String(16), index=True)  # credits | subscription
    title: Mapped[str] = mapped_column(String(120))
    plan: Mapped[Plan | None] = mapped_column(_enum(Plan), nullable=True)
    credits: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    price: Mapped[int] = mapped_column(BigInteger)  # تومان
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sort: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    created_at: Mapped[datetime] = _ts()


class Wallet(Base):
    """موجودی کیف پول هر مربی. تغییر موجودی فقط با تراکنش اتمی و ثبت رکورد انجام می‌شود."""

    __tablename__ = "wallets"

    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), primary_key=True)
    balance: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class WalletTransaction(Base):
    """دفتر کل فقط‌افزودنی کیف پول؛ مانده‌ی قبل/بعد در هر تراکنش ثبت می‌شود."""

    __tablename__ = "wallet_transactions"

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    amount: Mapped[int] = mapped_column(BigInteger)  # مثبت = افزایش، منفی = کاهش
    balance_before: Mapped[int] = mapped_column(BigInteger)
    balance_after: Mapped[int] = mapped_column(BigInteger)
    kind: Mapped[str] = mapped_column(String(24), index=True)  # purchase | refund | referral_reward | admin_adjust | ...
    status: Mapped[str] = mapped_column(String(16), default="COMPLETED")
    ref: Mapped[str | None] = mapped_column(String(100), unique=True)  # کلید یکتای جلوگیری از پردازش دوباره
    description: Mapped[str] = mapped_column(String(300), default="")
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"), index=True)
    referral_id: Mapped[int | None] = mapped_column(Integer, index=True)
    actor_user_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _ts(index=True)


class Referral(Base):
    """معرفی: هر کاربر حداکثر یک بار معرفی می‌شود؛ پاداش پس از اولین خرید تأییدشده."""

    __tablename__ = "referrals"
    __table_args__ = (UniqueConstraint("referred_user_id", name="uq_referral_referred_user"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    referrer_coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    referred_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    code: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)  # PENDING | REWARDED | REVERSED
    first_invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"), index=True)
    reward_amount: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    referred_reward: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    qualified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()


class DiscountCode(Base):
    """کد تخفیف: درصدی یا مبلغ ثابت؛ سقف استفاده، انقضا و محصولات مجاز."""

    __tablename__ = "discount_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(24), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(12), default="percent")  # percent | fixed
    value: Mapped[int] = mapped_column(BigInteger)  # درصد (1..100) یا تومان
    max_uses: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 0 = نامحدود
    used_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    applies_to: Mapped[str | None] = mapped_column(String(16), nullable=True)  # None/all | credits | subscription
    active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _ts()


class DiscountRedemption(Base):
    """هر فاکتور تأییدشده حداکثر یک بار کد تخفیف را مصرف می‌کند."""

    __tablename__ = "discount_redemptions"
    __table_args__ = (UniqueConstraint("invoice_id", name="uq_discount_redemption_invoice"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    discount_id: Mapped[int] = mapped_column(ForeignKey("discount_codes.id"), index=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoices.id"), index=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    amount: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    created_at: Mapped[datetime] = _ts()
from app.utils.dates import utcnow


def _enum(e, length=24):
    return Enum(e, native_enum=False, length=length)


def _ts(**kw):
    return mapped_column(DateTime(timezone=True), default=utcnow, **kw)


class ActivationCode(Base):
    """کد فعال‌سازی مربی یا دعوت ورزشکار. فقط هش کد ذخیره می‌شود؛ انقضای خودکار ندارد."""

    __tablename__ = "activation_codes"

    id: Mapped[int] = mapped_column(primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    hint: Mapped[str] = mapped_column(String(8))  # چهار نویسه‌ی آخر برای شناسایی در فهرست
    kind: Mapped[CodeKind] = mapped_column(_enum(CodeKind))
    status: Mapped[CodeStatus] = mapped_column(_enum(CodeStatus), default=CodeStatus.ACTIVE, index=True)
    created_by_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    coach_id: Mapped[int | None] = mapped_column(ForeignKey("coaches.id"), index=True)  # فقط دعوت
    used_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = _ts()


class CodeAttempt(Base):
    """تلاش‌های ناموفق ورود کد؛ برای جلوگیری از حدس‌زدن."""

    __tablename__ = "code_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    telegram_id: Mapped[int] = mapped_column(BigInteger, index=True)
    created_at: Mapped[datetime] = _ts(index=True)


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    plan: Mapped[Plan] = mapped_column(_enum(Plan))
    amount: Mapped[int] = mapped_column(BigInteger)  # تومان
    status: Mapped[InvoiceStatus] = mapped_column(
        _enum(InvoiceStatus), default=InvoiceStatus.PENDING, index=True
    )
    card_number: Mapped[str] = mapped_column(String(32), default="")  # عکس لحظه‌ی صدور
    card_owner: Mapped[str] = mapped_column(String(100), default="")
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    receipt_file_id: Mapped[str | None] = mapped_column(String(300))
    receipt_path: Mapped[str | None] = mapped_column(String(300))
    receipt_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    receipt_sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reviewed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reject_reason: Mapped[str | None] = mapped_column(String(300))
    receipt_text: Mapped[str | None] = mapped_column(String(1000))   # رسید متنی
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), index=True)
    credits: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # اعتبار بسته
    original_amount: Mapped[int | None] = mapped_column(BigInteger)  # مبلغ پیش از کسر کیف پول
    wallet_used: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    discount_code_id: Mapped[int | None] = mapped_column(ForeignKey("discount_codes.id"), nullable=True, index=True)
    discount_amount: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    referral_code: Mapped[str | None] = mapped_column(String(24), nullable=True)
    expiry_reminded: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    admin_reminded: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")

    coach: Mapped["Coach"] = relationship(lazy="joined")  # noqa: F821
    product: Mapped["Product | None"] = relationship(lazy="joined")


class Ticket(Base):
    """گفتگوی پشتیبانی. هر کاربر حداکثر یک تیکت باز دارد (قید یکتای جزئی)."""

    __tablename__ = "tickets"
    __table_args__ = (Index("uq_tickets_one_open", "user_id", unique=True,
                            sqlite_where=text("status = 'OPEN'"), postgresql_where=text("status = 'OPEN'")),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    status: Mapped[str] = mapped_column(String(8), default="OPEN", index=True)  # OPEN | CLOSED
    created_at: Mapped[datetime] = _ts()
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    closed_by_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"))


class TicketMessage(Base):
    __tablename__ = "ticket_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id"), index=True)
    sender_user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    from_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    text: Mapped[str] = mapped_column(Text, default="")
    photo_file_id: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = _ts()


class CreditEntry(Base):
    __tablename__ = "credit_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(8))  # sub | admin | plan
    ref: Mapped[str | None] = mapped_column(String(60), unique=True)
    actor_user_id: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = _ts()


class Subscription(Base):
    """هر ردیف یک بازه‌ی اعتبار است. تمدید = ردیف جدید که بعد از پایان قبلی شروع می‌شود."""

    __tablename__ = "subscriptions"
    __table_args__ = (UniqueConstraint("invoice_id", name="uq_subscriptions_invoice_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    plan: Mapped[Plan] = mapped_column(_enum(Plan))
    invoice_id: Mapped[int | None] = mapped_column(ForeignKey("invoices.id"))
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    reminded_3d: Mapped[bool] = mapped_column(Boolean, default=False)
    reminded_1d: Mapped[bool] = mapped_column(Boolean, default=False)
    expired_notified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _ts()


class Exercise(Base):
    """حرکت کتابخانه‌ی مرکزی. coach_id خالی = حرکت مرکزی (فقط ادمین مدیریت می‌کند).

    رسانه‌ها هم‌زمان و مستقل‌اند: GIF محلی، لینک ویدئوی خارجی و MP4 محلی. افزودن یکی دیگری را حذف نمی‌کند.
    ستون‌های media_* قدیمی‌اند (قبل از جداسازی رسانه‌ها)؛ migration داده‌شان را به ستون‌های جدید کپی کرده و
    کد جدید فقط ستون‌های جدید را می‌خواند. حذف فیزیکی آن‌ها عمداً انجام نشده (بدون عملیات مخرب).
    coach_id غیرخالی = حرکت اختصاصیِ قدیمی یک مربی؛ در کتابخانه‌ی مربیان نمایش داده نمی‌شود و ادمین می‌تواند
    آن را به کتابخانه‌ی مرکزی منتقل کند.
    """

    __tablename__ = "exercises"
    __table_args__ = (UniqueConstraint("source", "source_id", name="uq_exercise_source"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int | None] = mapped_column(ForeignKey("coaches.id"), index=True)
    name: Mapped[str] = mapped_column(String(120), index=True)
    muscle_group: Mapped[str] = mapped_column(String(40), index=True)
    # --- رسانه‌های جدید ---
    gif_path: Mapped[str | None] = mapped_column(String(300))      # مسیر نسبی داخل storage
    gif_file_id: Mapped[str | None] = mapped_column(String(300))   # file_id تلگرام (ارسال سریع)
    gif_size: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    video_url: Mapped[str | None] = mapped_column(String(500))     # لینک ویدئوی خارجی
    video_path: Mapped[str | None] = mapped_column(String(300))    # MP4 محلی (اختیاری)
    video_file_id: Mapped[str | None] = mapped_column(String(300))
    video_size: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    image_path: Mapped[str | None] = mapped_column(String(300))    # تصویر JPG/PNG محلی
    image_file_id: Mapped[str | None] = mapped_column(String(300))
    image_size: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")
    # --- قدیمی (فقط خواندنیِ تاریخی؛ استفاده نمی‌شود) ---
    media_type: Mapped[MediaType] = mapped_column(_enum(MediaType), default=MediaType.NONE)
    media_file_id: Mapped[str | None] = mapped_column(String(300))
    media_path: Mapped[str | None] = mapped_column(String(300))
    media_url: Mapped[str | None] = mapped_column(String(500))
    media_size: Mapped[int] = mapped_column(BigInteger, default=0)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = _ts()
    # --- کتابخانه‌ی پیش‌فرض (import از snapshot) ---
    # source/source_id: هویت ثابت حرکتِ import‌شده («exdb» + شناسه‌ی upstream)؛ حرکت دستیِ ادمین هر دو را خالی دارد.
    source: Mapped[str | None] = mapped_column(String(20))
    source_id: Mapped[str | None] = mapped_column(String(40))
    name_en: Mapped[str | None] = mapped_column(String(120), index=True)     # نام انگلیسیِ upstream (برای جستجو)
    equipment: Mapped[str | None] = mapped_column(String(300))               # «|dumbbell|barbell|» برای فیلتر
    target_muscle: Mapped[str | None] = mapped_column(String(60))
    secondary_muscles: Mapped[str | None] = mapped_column(String(300))
    instructions: Mapped[str | None] = mapped_column(Text)                    # هر مرحله در یک خط
    gif_source_url: Mapped[str | None] = mapped_column(String(500))          # GIF پیش‌فرض (آدرس ثابت به commit)
    # فیلدهایی که ادمین دستی تغییر داده (csv: name,group,gif,equipment,instructions)؛ همگام‌سازی آن‌ها را بازنویسی نمی‌کند.
    customized: Mapped[str] = mapped_column(String(100), default="", server_default="")
    # توکن تصادفیِ لینک عمومی GIF؛ اولین بارِ اشتراک‌گذاری ساخته می‌شود.
    public_token: Mapped[str | None] = mapped_column(String(32), unique=True)

    @property
    def customized_fields(self) -> set[str]:
        return {f for f in (self.customized or "").split(",") if f}

    def mark_customized(self, *fields: str) -> None:
        self.customized = ",".join(sorted(self.customized_fields | set(fields)))

    def unmark_customized(self, *fields: str) -> None:
        self.customized = ",".join(sorted(self.customized_fields - set(fields)))

    @property
    def has_gif(self) -> bool:
        return bool(self.gif_path or self.gif_file_id or self.gif_source_url)

    @property
    def has_video_url(self) -> bool:
        return bool(self.video_url)

    @property
    def has_mp4(self) -> bool:
        return bool(self.video_path or self.video_file_id)

    @property
    def has_image(self) -> bool:
        return bool(self.image_path or self.image_file_id)

    @property
    def has_media(self) -> bool:
        return self.has_gif or self.has_image or self.has_video_url or self.has_mp4


class Program(Base):
    """برنامه‌ی تمرینی = فهرست مرتب حرکات. athlete_id خالی = برنامه‌ی مستقل مربی."""

    __tablename__ = "programs"

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    athlete_id: Mapped[int | None] = mapped_column(ForeignKey("athletes.id"), index=True, nullable=True)
    title: Mapped[str] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)  # توضیحات برنامه (اختیاری)
    # اطلاعات ورزشکار (برای برنامه‌های جدید بدون نیاز به حساب کاربری ورزشکار)
    athlete_name: Mapped[str | None] = mapped_column(String(120))
    athlete_weight: Mapped[str | None] = mapped_column(String(20))
    athlete_height: Mapped[str | None] = mapped_column(String(20))
    athlete_notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[ProgramStatus] = mapped_column(
        _enum(ProgramStatus), default=ProgramStatus.DRAFT, index=True
    )
    # قالب قابل‌استفاده‌ی مربی: برنامه‌ی ذخیره‌شده‌ای که در فهرست برنامه‌ها دیده نمی‌شود و اعتبار مصرف نمی‌کند.
    is_template: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0", index=True)
    # برنامه‌ی داخلی چرخه‌ی تمرینی: در فهرست برنامه‌های عادی دیده نمی‌شود و با حذف چرخه پاک می‌شود.
    cycle_id: Mapped[int | None] = mapped_column(ForeignKey("training_cycles.id"), index=True, nullable=True)
    created_at: Mapped[datetime] = _ts()
    share_token: Mapped[str | None] = mapped_column(String(32), unique=True)
    # آخرین بازدید انسانی؛ ۱۰ روز بی‌بازدیدی برنامه را منقضی می‌کند. پایان اشتراک مربی + ۷ روز مهلت تمدید ملاک حذف است.
    share_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # زمان «تأیید و ذخیره»؛ خالی = هنوز در مرحله‌ی ساخت (پیش‌نویس تأییدنشده)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # توکن نشست ویرایش فعلی؛ بعد از تأیید، اولین ویرایش موفق ۱ اعتبار با ref یکتا مصرف می‌کند
    edit_token: Mapped[str | None] = mapped_column(String(24), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    # مالک واحد آیتم‌ها: خود برنامه. ترتیب با position (سراسری در برنامه).
    items: Mapped[list["ProgramItem"]] = relationship(
        order_by="ProgramItem.position", cascade="all, delete-orphan", lazy="selectin"
    )
    # روزهای برنامه‌های قدیمی؛ برنامه‌های جدید روز ندارند. فقط برای نمایش/خروجی گروه‌بندی قدیمی.
    days: Mapped[list["ProgramDay"]] = relationship(
        order_by="ProgramDay.position", lazy="selectin", viewonly=True
    )
    # برنامه‌ی غذایی متصل به همین برنامه‌ی مراجع (اختیاری؛ یک برنامه می‌تواند تمرین، تغذیه یا هر دو داشته باشد)
    nutrition: Mapped["NutritionPlan | None"] = relationship(
        back_populates="program", uselist=False, cascade="all, delete-orphan", lazy="selectin"
    )


class ProgramDay(Base):
    """یک «جلسه‌ی تمرین» مستقل از برنامه (بدون تاریخ یا روز اجباری). برنامه‌ی تک‌جلسه‌ای هیچ ردیفی ندارد.

    نام جدول از نسخه‌های قبلی («روز») مانده تا داده‌ها و گزارش‌های تمرین دست نخورند. title خالی = «جلسه N».
    """

    __tablename__ = "program_days"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(80))
    notes: Mapped[str | None] = mapped_column(Text)  # راهنمای اجرای این جلسه


class TrainingCycle(Base):
    """چرخه‌ی تمرینی حرفه‌ای: فازها و هفته‌های مستقل از برنامه‌های عادی."""

    __tablename__ = "training_cycles"

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    notes: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    created_at: Mapped[datetime] = _ts()
    share_token: Mapped[str | None] = mapped_column(String(32), unique=True)
    share_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class CyclePhase(Base):
    """فاز چرخه: عنوان، هدف و توضیح؛ هفته‌ها با phase_id به آن وصل می‌شوند."""

    __tablename__ = "cycle_phases"

    id: Mapped[int] = mapped_column(primary_key=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey("training_cycles.id"), index=True)
    title: Mapped[str] = mapped_column(String(120))
    objective: Mapped[str | None] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _ts()


class CycleWeek(Base):
    """هفته‌ی چرخه؛ می‌تواند داخل فاز یا مستقل باشد و برنامه‌ی تمرینی/غذایی داشته باشد."""

    __tablename__ = "cycle_weeks"

    id: Mapped[int] = mapped_column(primary_key=True)
    cycle_id: Mapped[int] = mapped_column(ForeignKey("training_cycles.id"), index=True)
    phase_id: Mapped[int | None] = mapped_column(ForeignKey("cycle_phases.id"), index=True, nullable=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    title: Mapped[str] = mapped_column(String(80), default="", server_default="")
    notes: Mapped[str | None] = mapped_column(Text)
    start_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    program_id: Mapped[int | None] = mapped_column(ForeignKey("programs.id"), index=True, nullable=True)
    nutrition_program_id: Mapped[int | None] = mapped_column(ForeignKey("programs.id"), index=True, nullable=True)
    created_at: Mapped[datetime] = _ts()


class ProgramItem(Base):
    """یک حرکت در برنامه. همه‌ی جزئیات اختیاری‌اند؛ notes متن آزاد مربی است و دقیقاً همان‌طور ذخیره می‌شود."""

    __tablename__ = "program_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"), index=True)
    day_id: Mapped[int | None] = mapped_column(ForeignKey("program_days.id"), index=True)  # قدیمی
    position: Mapped[int] = mapped_column(Integer)
    exercise_id: Mapped[int | None] = mapped_column(ForeignKey("exercises.id"), index=True)
    exercise_name: Mapped[str] = mapped_column(String(120))  # عکس لحظه‌ای؛ تاریخچه سالم می‌ماند
    sets: Mapped[int | None] = mapped_column(Integer)
    reps: Mapped[str | None] = mapped_column(String(40))
    rest_seconds: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str | None] = mapped_column(Text)

    exercise: Mapped[Exercise | None] = relationship(lazy="joined")


class WorkoutLog(Base):
    """ثبت انجام یک روز تمرین توسط ورزشکار."""

    __tablename__ = "workout_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    athlete_id: Mapped[int] = mapped_column(ForeignKey("athletes.id"), index=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"), index=True)
    day_id: Mapped[int | None] = mapped_column(ForeignKey("program_days.id"))  # خالی = ثبت کل برنامه
    day_title: Mapped[str] = mapped_column(String(120))
    completed_at: Mapped[datetime] = _ts(index=True)


class ExportQuota(Base):
    """سهمیه‌ی روزانه‌ی خروجی آفلاین هر مربی (حداکثر یک خروجی موفق در روز)."""

    __tablename__ = "export_quotas"
    __table_args__ = (UniqueConstraint("coach_id", "day", name="uq_export_quota_coach_day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    coach_id: Mapped[int] = mapped_column(ForeignKey("coaches.id"), index=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    status: Mapped[str] = mapped_column(String(16), default="pending")  # pending | completed | failed
    kind: Mapped[str | None] = mapped_column(String(8), nullable=True)
    created_at: Mapped[datetime] = _ts()
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

class NutritionPlan(Base):
    """بخش تغذیه‌ی یک برنامه‌ی مراجع: هدف، اهداف روزانه‌ی درشت‌مغذی و راهنماها.

    یک‌به‌یک با Program است؛ وعده‌ها و اقلام غذایی زیرمجموعه‌ی آن‌اند.
    """

    __tablename__ = "program_nutrition"

    id: Mapped[int] = mapped_column(primary_key=True)
    program_id: Mapped[int] = mapped_column(ForeignKey("programs.id"), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(120), default="", server_default="")
    goal: Mapped[str | None] = mapped_column(String(24))  # fat_loss | muscle_gain | maintenance | performance | health
    daily_calories: Mapped[int | None] = mapped_column(Integer)
    protein_g: Mapped[float | None] = mapped_column(Float)
    carbs_g: Mapped[float | None] = mapped_column(Float)
    fat_g: Mapped[float | None] = mapped_column(Float)
    fiber_g: Mapped[float | None] = mapped_column(Float)
    water_ml: Mapped[int | None] = mapped_column(Integer)
    guidelines: Mapped[str | None] = mapped_column(Text)   # توصیه‌های کلی برنامه
    allergies: Mapped[str | None] = mapped_column(Text)    # حساسیت‌ها و محدودیت‌های غذایی
    supplements: Mapped[str | None] = mapped_column(Text)  # مکمل‌ها و زمان مصرف
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    program: Mapped["Program"] = relationship(back_populates="nutrition")
    meals: Mapped[list["NutritionMeal"]] = relationship(
        order_by="NutritionMeal.position", cascade="all, delete-orphan", lazy="selectin"
    )


class NutritionMeal(Base):
    """یک وعده‌ی غذایی (مثلاً صبحانه) با عنوان، ساعت، راهنما و اهداف اختیاری."""

    __tablename__ = "nutrition_meals"

    id: Mapped[int] = mapped_column(primary_key=True)
    nutrition_id: Mapped[int] = mapped_column(ForeignKey("program_nutrition.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(String(80))
    meal_time: Mapped[str | None] = mapped_column(String(20))  # ساعت پیشنهادی مثل 08:00
    notes: Mapped[str | None] = mapped_column(String(500))
    target_calories: Mapped[int | None] = mapped_column(Integer)
    target_protein_g: Mapped[float | None] = mapped_column(Float)
    target_carbs_g: Mapped[float | None] = mapped_column(Float)
    target_fat_g: Mapped[float | None] = mapped_column(Float)

    items: Mapped[list["NutritionItem"]] = relationship(
        order_by="NutritionItem.position", cascade="all, delete-orphan", lazy="selectin"
    )


class NutritionItem(Base):
    """یک قلم غذایی داخل وعده با مقدار و درشت‌مغذی‌های اختیاری."""

    __tablename__ = "nutrition_items"

    id: Mapped[int] = mapped_column(primary_key=True)
    meal_id: Mapped[int] = mapped_column(ForeignKey("nutrition_meals.id"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    food_name: Mapped[str] = mapped_column(String(160))
    amount: Mapped[str | None] = mapped_column(String(60))   # مقدار/پیمانه، مثل «۱۰۰ گرم» یا «۱ عدد»
    calories: Mapped[float | None] = mapped_column(Float)
    protein_g: Mapped[float | None] = mapped_column(Float)
    carbs_g: Mapped[float | None] = mapped_column(Float)
    fat_g: Mapped[float | None] = mapped_column(Float)
    substitute: Mapped[str | None] = mapped_column(String(160))  # جایگزین
    notes: Mapped[str | None] = mapped_column(String(300))
