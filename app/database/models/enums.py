import enum


class Role(str, enum.Enum):
    ADMIN = "ADMIN"
    COACH = "COACH"
    ATHLETE = "ATHLETE"


class CodeKind(str, enum.Enum):
    COACH_ACTIVATION = "COACH_ACTIVATION"
    ATHLETE_INVITE = "ATHLETE_INVITE"


class CodeStatus(str, enum.Enum):
    ACTIVE = "ACTIVE"
    USED = "USED"
    REVOKED = "REVOKED"


class Plan(str, enum.Enum):
    MONTHLY = "MONTHLY"
    YEARLY = "YEARLY"
    TRIAL = "TRIAL"
    MANUAL = "MANUAL"  # اعطای دستی توسط ادمین
    CREDITS = "CREDITS"  # بسته‌ی اعتبار ساخت برنامه


class InvoiceStatus(str, enum.Enum):
    PENDING = "PENDING"            # منتظر رسید
    RECEIPT_SENT = "RECEIPT_SENT"  # منتظر بررسی ادمین
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"
    REFUNDED = "REFUNDED"          # برگشت وجه / ابطال پس از تأیید


class MediaType(str, enum.Enum):
    NONE = "NONE"
    GIF = "GIF"
    MP4 = "MP4"
    URL = "URL"


class ProgramStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    ARCHIVED = "ARCHIVED"
