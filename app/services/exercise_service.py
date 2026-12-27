from __future__ import annotations

import re

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Exercise, ProgramItem, Role
from app.security.audit import record_audit
from app.security.authorization import AuthContext, require_role
from app.services.storage import LocalStorage, delete_after_commit

MUSCLE_GROUPS = ["سینه", "پشت", "سرشانه", "جلو بازو", "پشت بازو", "پا", "شکم", "ساعد", "حرکات ترکیبی", "کاردیو"]
_OLD_GROUPS = {"شانه": "سرشانه", "باسن": "پا", "ساق": "پا", "کل بدن": "حرکات ترکیبی"}

_SEED = {
    "سینه": ["پرس سینه هالتر", "پرس سینه دمبل", "پرس سینه بالا شیب‌دار", "فلای دمبل", "شنا سوئدی", "پارالل"],
    "پشت": ["بارفیکس", "لت پول‌داون", "زیربغل سیم‌کش", "زیربغل هالتر", "ددلیفت", "تی‌بار"],
    "سرشانه": ["پرس سرشانه دمبل", "نشر از جانب", "نشر از جلو", "نشر خم", "شراگ"],
    "جلو بازو": ["جلو بازو هالتر", "جلو بازو دمبل", "جلو بازو چکشی", "جلو بازو لارنس"],
    "پشت بازو": ["پشت بازو سیم‌کش", "پشت بازو دمبل خوابیده", "دیپ", "پشت بازو بالای سر"],
    "پا": ["اسکات", "پرس پا", "جلو پا", "پشت پا", "لانج", "اسکات بلغاری", "هیپ تراست", "کیک‌بک",
           "ددلیفت رومانیایی", "ساق پا ایستاده", "ساق پا نشسته"],
    "شکم": ["کرانچ", "پلانک", "بالا آوردن پا"],
    "کاردیو": ["دویدن روی تردمیل", "دوچرخه ثابت", "طناب‌زدن"],
}


async def seed_global(session: AsyncSession) -> int:
    """کتابخانه‌ی عمومی اولیه (فقط نام و گروه عضلانی؛ رسانه را ادمین اضافه می‌کند). تکراری نمی‌سازد."""
    if (await session.execute(select(func.count()).select_from(Exercise).where(Exercise.coach_id.is_(None)))).scalar_one():
        return 0
    n = 0
    for group, names in _SEED.items():
        for name in names:
            session.add(Exercise(coach_id=None, name=name, muscle_group=group))
            n += 1
    await session.flush()
    return n


KINDS = ("gif", "image", "mp4", "url")  # ترتیب نمایش؛ هر چهار نوع مستقل از هم‌اند
KIND_LABEL = {"gif": "GIF", "image": "تصویر", "mp4": "MP4", "url": "لینک ویدئو"}
KIND_ICON = {"gif": "🎞", "image": "🖼", "mp4": "🎬", "url": "👁"}
FILE_KINDS = ("gif", "image", "mp4")  # انواعی که فایل محلی دارند
# هر خانه چه نوع فایلی را (بر اساس محتوای واقعی) می‌پذیرد. GIF را تلگرام معمولاً MP4 بی‌صدا می‌کند.
ACCEPTS = {"gif": {"gif", "mp4"}, "mp4": {"mp4"}, "image": {"jpg", "png"}}
FOLDER = {"gif": "exercises/gifs", "mp4": "exercises/videos", "image": "exercises/images"}
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # سقف sendPhoto تلگرام


def detect_file_type(raw: bytes) -> str | None:
    """نوع واقعی فایل از روی بایت‌های ابتدایی (نه پسوند/MIME): gif | mp4 | jpg | png | None."""
    if raw[:6] in (b"GIF87a", b"GIF89a"):
        return "gif"
    if raw[:3] == b"\xff\xd8\xff":
        return "jpg"
    if raw[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if raw[4:8] == b"ftyp":
        return "mp4"
    return None

# --- تجهیزات (کلید upstream → برچسب فارسی). ترتیب = ایندکس در callbackها؛ فقط به انتها اضافه کنید. ---
EQUIPMENT_FA = {
    "body weight": "وزن بدن", "dumbbell": "دمبل", "barbell": "هالتر", "cable": "سیم‌کش", "band": "کش",
    "smith machine": "دستگاه اسمیت", "weighted": "با وزنه‌ی اضافه", "stability ball": "توپ سوئیسی",
    "leverage machine": "دستگاه اهرمی", "assisted": "کمکی (اسیست)", "medicine ball": "توپ مدیسین‌بال",
    "sled machine": "دستگاه اسلد", "rope": "طناب", "roller": "فوم رولر", "resistance band": "کش مقاومتی",
    "ez barbell": "هالتر EZ", "bosu ball": "بوسو", "olympic barbell": "هالتر المپیک", "wheel roller": "چرخ شکم",
    "skierg machine": "اسکی‌ارگ", "hammer": "چکش", "stationary bike": "دوچرخه ثابت", "tire": "لاستیک",
    "trap bar": "هالتر شش‌ضلعی", "elliptical machine": "الپتیکال", "stepmill machine": "پله‌نورد",
    "kettlebell": "کتل‌بل", "upper body ergometer": "ارگومتر دست",
}
EQUIPMENT_KEYS = tuple(EQUIPMENT_FA)


def equipment_list(ex: Exercise) -> list[str]:
    return [k for k in (ex.equipment or "").split("|") if k]


def equipment_pack(keys) -> str | None:
    keys = [k for k in EQUIPMENT_KEYS if k in set(keys)]  # ترتیب ثابت و حذف کلید ناشناخته
    return "|" + "|".join(keys) + "|" if keys else None


def equipment_text(ex: Exercise) -> str:
    return "، ".join(EQUIPMENT_FA.get(k, k) for k in equipment_list(ex))


_URL_RE = re.compile(r"^https?://[^\s<>\"']{4,480}$", re.I)


class ExerciseError(Exception):
    """خطای قابل‌نمایش به ادمین (پیام فارسی)."""


def _admin(ctx: AuthContext) -> None:
    """همه‌ی عملیات تغییر کتابخانه فقط برای ادمین؛ بررسی در بک‌اند، نه فقط پنهان‌کردن دکمه."""
    require_role(ctx, Role.ADMIN)


def normalize_url(raw: str | None) -> str:
    url = (raw or "").strip()
    if not _URL_RE.match(url):
        raise ExerciseError("لینک معتبر نیست. باید با http:// یا https:// شروع شود و فاصله نداشته باشد.")
    return url


def has_kind(ex: Exercise, kind: str) -> bool:
    return {"gif": ex.has_gif, "url": ex.has_video_url, "mp4": ex.has_mp4, "image": ex.has_image}[kind]


def _missing_clause(kind: str):
    return {
        "gif": (Exercise.gif_path.is_(None) & Exercise.gif_file_id.is_(None) & Exercise.gif_source_url.is_(None)),
        "url": Exercise.video_url.is_(None),
        "mp4": (Exercise.video_path.is_(None) & Exercise.video_file_id.is_(None)),
        "image": (Exercise.image_path.is_(None) & Exercise.image_file_id.is_(None)),
    }[kind]


def _central():
    return Exercise.coach_id.is_(None), Exercise.is_archived.is_(False)


_PERSIAN = re.compile(r"[\u0600-\u06FF]")
_FOLD = str.maketrans({"ي": "ی", "ك": "ک", "ى": "ی", "أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ۀ": "ه",
                       "\u200c": " ", "ـ": None})


def is_persian(text: str | None) -> bool:
    return bool(_PERSIAN.search(text or ""))


def fold(text: str) -> str:
    """یکسان‌سازی برای جستجو: ی/ک عربی، آ، نیم‌فاصله، اِعراب و حروف بزرگ."""
    text = re.sub(r"[\u064B-\u065F]", "", (text or "").translate(_FOLD))
    return " ".join(text.lower().split())


_aliases_cache: dict[str, str] | None = None


def _aliases(ex_source_id: str | None) -> str:
    global _aliases_cache
    if _aliases_cache is None:
        from app.services.library_service import load_curated
        _aliases_cache = {c.get("id") or c.get("key"): c["aliases"] for c in load_curated()}
    return _aliases_cache.get(ex_source_id or "", "")


async def _matching_ids(session: AsyncSession, stmt, query: str) -> list[int]:
    """هر کلمه‌ی عبارت باید در نام فارسی/انگلیسی/مترادف باشد (فاصله‌ها نادیده: «جلوبازو» = «جلو بازو»)."""
    tokens = fold(query).split()
    cols = stmt.with_only_columns(Exercise.id, Exercise.name, Exercise.name_en, Exercise.source_id)
    out = []
    for ex_id, name, name_en, sid in (await session.execute(cols)).all():
        hay = fold(f"{name} {name_en or ''} {_aliases(sid).replace(',', ' ')}").replace(" ", "")
        if tokens and all(t in hay for t in tokens):
            out.append(ex_id)
    return out


async def normalize_groups(session: AsyncSession) -> None:
    for old, new in _OLD_GROUPS.items():
        for ex in (await session.execute(select(Exercise).where(Exercise.muscle_group == old))).scalars():
            ex.muscle_group = new
    await session.flush()


async def localize_program_names(session: AsyncSession) -> int:
    """نام انگلیسیِ ذخیره‌شده در برنامه‌های قدیمی را با نام فارسی فعلیِ همان حرکت (همان شناسه) جایگزین می‌کند."""
    rows = (await session.execute(select(ProgramItem, Exercise.name).join(Exercise, Exercise.id == ProgramItem.exercise_id))).all()
    n = 0
    for item, name in rows:
        if is_persian(name) and not is_persian(item.exercise_name):
            item.exercise_name = name
            n += 1
    await session.flush()
    return n


def _clean_name(name: str | None) -> str:
    name = re.sub(r"\s+", " ", name or "").strip()
    if len(name) < 2:
        raise ExerciseError("نام حرکت خیلی کوتاه است.")
    if not is_persian(name):
        raise ExerciseError("نام حرکت باید فارسی باشد (استفاده از عبارت‌هایی مثل TRX کنار متن فارسی مجاز است).")
    return name[:120]


# ---------------- خواندن (مربی و ادمین) ----------------
async def search(session: AsyncSession, *, group: str | None = None, query: str | None = None,
                 missing: str | None = None, equipment: str | None = None, offset: int = 0, limit: int = 8):
    """کتابخانه‌ی مرکزی. مربی فقط همین را می‌بیند؛ حرکات اختصاصیِ قدیمی نمایش داده نمی‌شوند."""
    stmt = select(Exercise).where(*_central())
    if group:
        stmt = stmt.where(Exercise.muscle_group == group)
    if equipment:
        stmt = stmt.where(Exercise.equipment.like(f"%|{equipment}|%"))
    if missing:
        stmt = stmt.where(_missing_clause(missing))
    if query:
        stmt = stmt.where(Exercise.id.in_(await _matching_ids(session, stmt, query)))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(Exercise.name, Exercise.id).offset(offset).limit(limit))).scalars().all()
    return rows, total


async def get_central(session: AsyncSession, exercise_id: int) -> Exercise | None:
    ex = await session.get(Exercise, exercise_id)
    return ex if ex and ex.coach_id is None and not ex.is_archived else None


async def get_for_admin(session: AsyncSession, ctx: AuthContext, exercise_id: int) -> Exercise | None:
    """ادمین علاوه بر مرکزی، حرکات اختصاصیِ قدیمی مربیان را هم می‌بیند (برای انتقال)."""
    _admin(ctx)
    ex = await session.get(Exercise, exercise_id)
    return ex if ex and not ex.is_archived else None


async def stats(session: AsyncSession) -> dict[str, int]:
    async def n(*cond):
        return (await session.execute(select(func.count()).select_from(Exercise).where(*_central(), *cond))).scalar_one()
    return {
        "total": await n(),
        "no_gif": await n(_missing_clause("gif")),
        "no_url": await n(_missing_clause("url")),
        "no_mp4": await n(_missing_clause("mp4")),
        "no_image": await n(_missing_clause("image")),
        "legacy": await count_legacy(session),
        "library": await n(Exercise.source.is_not(None)),
        "disabled": await count_disabled(session),
    }


async def next_missing(session: AsyncSession, kind: str, skip_ids: list[int] | None = None) -> Exercise | None:
    stmt = select(Exercise).where(*_central(), _missing_clause(kind))
    if skip_ids:
        stmt = stmt.where(Exercise.id.not_in(skip_ids))
    return (await session.execute(stmt.order_by(Exercise.name, Exercise.id).limit(1))).scalar_one_or_none()


async def count_legacy(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(Exercise).where(
        Exercise.coach_id.is_not(None), Exercise.is_archived.is_(False)))).scalar_one()


async def count_disabled(session: AsyncSession) -> int:
    return (await session.execute(select(func.count()).select_from(Exercise).where(
        Exercise.coach_id.is_(None), Exercise.is_archived.is_(True), ~_in_bank()))).scalar_one()


def _in_bank():
    """پنهان‌شده توسط فهرست منتخب (نه غیرفعال‌شده توسط ادمین)."""
    return Exercise.customized.like("%catalog%")


async def list_bank(session: AsyncSession, ctx: AuthContext, *, query: str | None = None, offset: int = 0, limit: int = 8):
    """بانک کامل؛ حرکت‌هایی که در برنامه‌ها استفاده شده‌اند اول می‌آیند."""
    _admin(ctx)
    stmt = select(Exercise).where(Exercise.coach_id.is_(None), Exercise.is_archived.is_(True), _in_bank())
    if query:
        stmt = stmt.where(Exercise.id.in_(await _matching_ids(session, stmt, query)))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    used = select(func.count()).where(ProgramItem.exercise_id == Exercise.id).scalar_subquery()
    rows = (await session.execute(stmt.order_by(used.desc(), Exercise.name, Exercise.id).offset(offset).limit(limit))).scalars().all()
    return rows, total


async def activate_from_bank(session: AsyncSession, ctx: AuthContext, ex: Exercise, name: str) -> None:
    await rename(session, ctx, ex, name)
    await restore(session, ctx, ex)


async def disable(session: AsyncSession, ctx: AuthContext, ex: Exercise) -> None:
    """غیرفعال‌سازی برگشت‌پذیر؛ رسانه و برنامه‌های موجود دست‌نخورده می‌مانند."""
    _admin(ctx)
    ex.unmark_customized("catalog", "active")
    ex.is_archived = True
    await session.flush()
    await _audit(session, ctx, "exercise.disable", ex, name=ex.name)


async def list_disabled(session: AsyncSession, ctx: AuthContext, *, offset: int = 0, limit: int = 8):
    """حرکات مرکزیِ غیرفعال‌شده (حذف‌شده توسط ادمین) برای بازگردانی."""
    _admin(ctx)
    stmt = select(Exercise).where(Exercise.coach_id.is_(None), Exercise.is_archived.is_(True), ~_in_bank())
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(Exercise.name, Exercise.id).offset(offset).limit(limit))).scalars().all()
    return rows, total


async def get_disabled(session: AsyncSession, ctx: AuthContext, exercise_id: int) -> Exercise | None:
    _admin(ctx)
    ex = await session.get(Exercise, exercise_id)
    return ex if ex and ex.coach_id is None and ex.is_archived else None


async def restore(session: AsyncSession, ctx: AuthContext, ex: Exercise) -> None:
    _admin(ctx)
    if not is_persian(ex.name):
        raise ExerciseError("ابتدا برای این حرکت نام فارسی ثبت کنید.")
    dup = (await session.execute(select(Exercise.id).where(
        *_central(), func.lower(Exercise.name) == ex.name.lower(), Exercise.id != ex.id))).first()
    if dup:
        raise ExerciseError("حرکتی فعال با همین نام هست؛ ابتدا نام یکی را تغییر دهید.")
    ex.is_archived = False
    ex.unmark_customized("catalog")
    ex.mark_customized("active")    # فهرست منتخب دیگر پنهانش نمی‌کند
    await session.flush()
    await _audit(session, ctx, "exercise.restore", ex)


async def list_legacy(session: AsyncSession, ctx: AuthContext, *, offset: int = 0, limit: int = 8):
    _admin(ctx)
    stmt = select(Exercise).where(Exercise.coach_id.is_not(None), Exercise.is_archived.is_(False))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(Exercise.name, Exercise.id).offset(offset).limit(limit))).scalars().all()
    return rows, total


async def storage_used(session: AsyncSession, coach_id: int) -> int:
    """حجم رسانه‌ی حرکات اختصاصیِ قدیمی یک مربی (برای نمایش در جزئیات مربی)."""
    return (await session.execute(
        select(func.coalesce(func.sum(Exercise.gif_size + Exercise.video_size + Exercise.image_size), 0)).where(Exercise.coach_id == coach_id)
    )).scalar_one()


async def total_media_bytes(session: AsyncSession) -> int:
    return (await session.execute(select(func.coalesce(func.sum(Exercise.gif_size + Exercise.video_size + Exercise.image_size), 0)))).scalar_one()


# ---------------- تغییر (فقط ادمین) ----------------
async def _audit(session, ctx, action, ex, **details):
    await record_audit(session, action=action, actor_user_id=ctx.user_id, actor_telegram_id=ctx.telegram_id,
                       target_type="exercise", target_id=ex.id, details=details or None)


async def create(session: AsyncSession, ctx: AuthContext, name: str, group: str) -> Exercise:
    _admin(ctx)
    name = _clean_name(name)
    if group not in MUSCLE_GROUPS:
        raise ExerciseError("گروه عضلانی نامعتبر است.")
    dup = (await session.execute(select(Exercise.id).where(*_central(), func.lower(Exercise.name) == name.lower()))).first()
    if dup:
        raise ExerciseError("حرکتی با این نام قبلاً ثبت شده است.")
    ex = Exercise(coach_id=None, name=name[:120], muscle_group=group)
    session.add(ex)
    await session.flush()
    await _audit(session, ctx, "exercise.create", ex, name=ex.name)
    return ex


async def rename(session: AsyncSession, ctx: AuthContext, ex: Exercise, name: str) -> None:
    _admin(ctx)
    name = _clean_name(name)
    dup = (await session.execute(select(Exercise.id).where(
        *_central(), func.lower(Exercise.name) == name.lower(), Exercise.id != ex.id))).first()
    if dup:
        raise ExerciseError("حرکتی با این نام قبلاً ثبت شده است.")
    old, ex.name = ex.name, name[:120]
    ex.mark_customized("name")  # همگام‌سازی کتابخانه‌ی پیش‌فرض این نام را بازنویسی نمی‌کند
    await session.flush()
    await localize_program_names(session)
    await _audit(session, ctx, "exercise.rename", ex, old=old, new=ex.name)


async def set_group(session: AsyncSession, ctx: AuthContext, ex: Exercise, group: str) -> None:
    _admin(ctx)
    if group not in MUSCLE_GROUPS:
        raise ExerciseError("گروه عضلانی نامعتبر است.")
    ex.muscle_group = group
    ex.mark_customized("group")
    await session.flush()
    await _audit(session, ctx, "exercise.group", ex, group=group)


async def set_url(session: AsyncSession, ctx: AuthContext, ex: Exercise, raw_url: str) -> str:
    """افزودن/جایگزینی لینک؛ GIF و MP4 دست‌نخورده می‌مانند."""
    _admin(ctx)
    ex.video_url = normalize_url(raw_url)
    await session.flush()
    await _audit(session, ctx, "exercise.url.set", ex, url=ex.video_url)
    return ex.video_url


async def set_file(session: AsyncSession, storage: LocalStorage, ctx: AuthContext, ex: Exercise, kind: str, *,
                   path: str, file_id: str | None, size: int) -> None:
    """ذخیره‌ی GIF / MP4 / تصویر (جایگزین فایل قبلی همان نوع؛ نوع‌های دیگر دست‌نخورده)."""
    _admin(ctx)
    if kind == "image":
        delete_after_commit(session, storage, ex.image_path)
        ex.image_path, ex.image_file_id, ex.image_size = path, file_id, size
    elif kind == "gif":
        delete_after_commit(session, storage, ex.gif_path)
        ex.gif_path, ex.gif_file_id, ex.gif_size = path, file_id, size
        ex.gif_source_url = None          # GIF پیش‌فرض دیگر برنمی‌گردد
        ex.mark_customized("gif")
    elif kind == "mp4":
        delete_after_commit(session, storage, ex.video_path)
        ex.video_path, ex.video_file_id, ex.video_size = path, file_id, size
    else:
        raise ExerciseError("نوع رسانه نامعتبر است.")
    await session.flush()
    await _audit(session, ctx, f"exercise.{kind}.set", ex, size=size)


async def clear_kind(session: AsyncSession, storage: LocalStorage, ctx: AuthContext, ex: Exercise, kind: str) -> None:
    _admin(ctx)
    if kind == "image":
        delete_after_commit(session, storage, ex.image_path)
        ex.image_path = ex.image_file_id = None
        ex.image_size = 0
    elif kind == "gif":
        delete_after_commit(session, storage, ex.gif_path)
        ex.gif_path = ex.gif_file_id = ex.gif_source_url = None   # حذفِ عمدی؛ دوباره دانلود/همگام نمی‌شود
        ex.gif_size = 0
        ex.mark_customized("gif")
    elif kind == "mp4":
        delete_after_commit(session, storage, ex.video_path)
        ex.video_path = ex.video_file_id = None
        ex.video_size = 0
    elif kind == "url":
        ex.video_url = None
    else:
        raise ExerciseError("نوع رسانه نامعتبر است.")
    await session.flush()
    await _audit(session, ctx, f"exercise.{kind}.clear", ex)


def normalize_instructions(raw: str | None) -> str | None:
    lines = [re.sub(r"^(step\s*:?\s*)?\d+\s*[.:)\-]*\s*", "", ln.strip(), flags=re.I) for ln in (raw or "").splitlines()]
    text = "\n".join(ln for ln in lines if ln)
    if len(text) > 3000:
        raise ExerciseError("متن آموزش خیلی بلند است (حداکثر ۳۰۰۰ نویسه).")
    return text or None


async def set_instructions(session: AsyncSession, ctx: AuthContext, ex: Exercise, raw: str | None) -> None:
    _admin(ctx)
    ex.instructions = normalize_instructions(raw)
    ex.mark_customized("instructions")
    await session.flush()
    await _audit(session, ctx, "exercise.instructions", ex, cleared=ex.instructions is None)


async def toggle_equipment(session: AsyncSession, ctx: AuthContext, ex: Exercise, key: str) -> None:
    _admin(ctx)
    if key not in EQUIPMENT_FA:
        raise ExerciseError("تجهیز نامعتبر است.")
    cur = set(equipment_list(ex))
    cur.symmetric_difference_update({key})
    ex.equipment = equipment_pack(cur)
    ex.mark_customized("equipment")
    await session.flush()
    await _audit(session, ctx, "exercise.equipment", ex, equipment=ex.equipment)


async def adopt(session: AsyncSession, ctx: AuthContext, ex: Exercise) -> None:
    """انتقال حرکت اختصاصیِ قدیمی مربی به کتابخانه‌ی مرکزی (برنامه‌های موجود سالم می‌مانند)."""
    _admin(ctx)
    if ex.coach_id is None:
        return
    dup = (await session.execute(select(Exercise.id).where(
        *_central(), func.lower(Exercise.name) == ex.name.lower()))).first()
    if dup:
        raise ExerciseError("حرکتی با همین نام در کتابخانه‌ی مرکزی هست؛ نام را تغییر دهید یا این را حذف کنید.")
    ex.coach_id = None
    await session.flush()
    await _audit(session, ctx, "exercise.adopt", ex)


async def delete_exercise(session: AsyncSession, storage: LocalStorage, ctx: AuthContext, ex: Exercise) -> str:
    """حذف حرکت.

    * حرکتِ کتابخانه‌ی پیش‌فرض → فقط «غیرفعال» می‌شود (tombstone)؛ رسانه و شخصی‌سازی‌ها می‌مانند و ادمین هر وقت
      بخواهد بازمی‌گرداند. همگام‌سازی هم دوباره فعالش نمی‌کند.
    * حرکت دستیِ استفاده‌شده در برنامه → بایگانی؛ رسانه‌ها حفظ می‌شوند.
    * حرکت دستیِ بلااستفاده → حذف کامل.
    """
    _admin(ctx)
    used = (await session.execute(
        select(func.count()).select_from(ProgramItem).where(ProgramItem.exercise_id == ex.id)
    )).scalar_one()
    if ex.source:
        await disable(session, ctx, ex)
        return "disabled"
    await _audit(session, ctx, "exercise.delete", ex, name=ex.name, archived=bool(used))
    if used:        # رسانه‌ها می‌مانند تا برنامه‌های قدیمی کامل نمایش داده شوند
        ex.is_archived = True
        await session.flush()
        return "archived"
    delete_after_commit(session, storage, ex.gif_path)
    delete_after_commit(session, storage, ex.video_path)
    delete_after_commit(session, storage, ex.image_path)
    await session.delete(ex)
    await session.flush()
    return "deleted"


def exercise_link(bot_username: str, exercise_id: int) -> str:
    """تنها سازنده‌ی لینک مستقیم حرکت (اشتراک‌گذاری و خروجی متنی)."""
    return f"https://t.me/{bot_username}?start=ex_{exercise_id}"


def media_badges(ex: Exercise) -> str:
    """نشانگر کوتاه رسانه‌ها برای دکمه‌ها: 🎞 GIF، 🖼 تصویر، 🎬 MP4، 👁 لینک."""
    return "".join(KIND_ICON[k] for k in KINDS if has_kind(ex, k))
