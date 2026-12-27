"""کتابخانه‌ی پیش‌فرض حرکات: import از snapshot محلی، همگام‌سازی امن و ذخیره‌ی محلی GIFها.

معماری (چرا ترکیبی):
* **متن/متادیتا** (نام، گروه، تجهیزات، آموزش) از یک snapshot ثابتِ داخل پروژه (app/data/exercise_library) به
  دیتابیس import می‌شود؛ بدون شبکه، سریع، قابل جستجو/فیلتر با SQL و مستقل از در دسترس بودن GitHub.
* **GIF**: برای هر حرکت آدرسِ ثابتِ همان commit ذخیره می‌شود (gif_source_url). تا وقتی نسخه‌ی محلی نیست، تلگرام
  مستقیم از همین آدرس می‌گیرد؛ یک کار پس‌زمینه GIFها را در storage محلی هم ذخیره می‌کند (ارسال سریع، PDF، پایداری).
* **هرگز** هنگام اجرای ربات چیزی از GitHub خوانده نمی‌شود، مگر خودِ GIFها.

حفاظت از تغییرات ادمین (قراردادِ مالکیت فیلد):
* هر حرکتِ import‌شده با (source, source_id) شناخته می‌شود؛ تکراری ساخته نمی‌شود و همگام‌سازی idempotent است.
* فیلدی که ادمین تغییر داده در Exercise.customized ثبت می‌شود و همگام‌سازی آن را دست نمی‌زند.
* حرکتِ حذف‌شده‌ی ادمین «غیرفعال» می‌ماند و دوباره ساخته/فعال نمی‌شود.
* رسانه‌هایی که ادمین اضافه کرده (MP4، تصویر، لینک، GIF جایگزین) هرگز لمس نمی‌شوند.
* حرکت‌هایی که از upstream حذف شده‌اند پاک نمی‌شوند (برنامه‌ها سالم می‌مانند).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Exercise
from app.services import exercise_service as es, gif
from app.services.storage import LocalStorage

log = logging.getLogger(__name__)

SOURCE = "exdb"
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "exercise_library"
MAX_GIF_BYTES = 8 * 1024 * 1024

# ماهیچه‌ی هدفِ upstream → گروه عضلانیِ فارسیِ ربات
GROUP_MAP = {
    "pectorals": "سینه", "serratus anterior": "سینه",
    "lats": "پشت", "upper back": "پشت", "spine": "پشت",
    "delts": "سرشانه", "traps": "سرشانه", "levator scapulae": "سرشانه",
    "biceps": "جلو بازو", "triceps": "پشت بازو", "forearms": "ساعد",
    "quads": "پا", "hamstrings": "پا", "adductors": "پا",
    "glutes": "پا", "abductors": "پا",
    "abs": "شکم", "calves": "پا", "cardiovascular system": "کاردیو",
}
DEFAULT_GROUP = "حرکات ترکیبی"
LOCAL_SOURCE = "fc"   # حرکت‌های منتخبی که معادلی در upstream ندارند (بدون GIF پیش‌فرض)


def load_curated(directory: Path = DATA_DIR) -> list[dict]:
    """فهرست منتخبِ پیش‌فرض: نام فارسی، گروه و مترادف‌ها. بقیه‌ی حرکات upstream در «بانک کامل» ادمین می‌مانند."""
    return json.loads((directory / "curated.json").read_text("utf-8"))

# حرکت‌های پایه‌ی فارسیِ قبلی ↔ معادلِ دقیق در upstream (نامِ تمیزشده). فقط تطبیق‌های مطمئن؛ مابقی دست‌نخورده می‌مانند.
# حرکتِ موجود حفظ می‌شود (شناسه و ارجاع برنامه‌ها ثابت) و GIF/تجهیزات/آموزش به همان ردیف اضافه می‌شود.
SEED_MATCH = {
    "پرس سینه هالتر": "barbell bench press", "پرس سینه دمبل": "dumbbell bench press",
    "پرس سینه بالا شیب‌دار": "barbell incline bench press", "فلای دمبل": "dumbbell fly",
    "شنا سوئدی": "push-up", "پارالل": "chest dip", "بارفیکس": "pull-up",
    "لت پول‌داون": "cable lat pulldown full range of motion", "زیربغل سیم‌کش": "cable seated row",
    "زیربغل هالتر": "barbell bent over row", "ددلیفت": "barbell deadlift", "تی‌بار": "lever t bar row",
    "پرس سرشانه دمبل": "dumbbell seated shoulder press", "نشر از جانب": "dumbbell lateral raise",
    "نشر از جلو": "dumbbell front raise", "نشر خم": "dumbbell rear lateral raise", "شراگ": "dumbbell shrug",
    "جلو بازو هالتر": "barbell curl", "جلو بازو دمبل": "dumbbell biceps curl",
    "جلو بازو چکشی": "dumbbell hammer curl", "جلو بازو لارنس": "barbell preacher curl",
    "پشت بازو سیم‌کش": "cable pushdown", "پشت بازو دمبل خوابیده": "dumbbell lying triceps extension",
    "دیپ": "triceps dip", "پشت بازو بالای سر": "cable overhead triceps extension (rope attachment)",
    "اسکات": "barbell full squat", "پرس پا": "sled 45° leg press", "لانج": "dumbbell lunge",
    "اسکات بلغاری": "dumbbell single leg split squat", "ددلیفت رومانیایی": "barbell romanian deadlift",
    "کرانچ": "crunch floor", "بالا آوردن پا": "lying leg raise flat bench", "ساق پا ایستاده": "lever standing calf raise",
    "ساق پا نشسته": "dumbbell seated calf raise",
}


class LibraryError(Exception):
    pass


@dataclass
class SyncReport:
    total: int = 0
    created: int = 0
    adopted: int = 0       # حرکت موجود به کتابخانه‌ی پیش‌فرض وصل شد (بدون ساخت تکراری)
    updated: int = 0
    unchanged: int = 0
    protected: int = 0     # فیلدهایی که به‌خاطر شخصی‌سازی ادمین دست‌نخورده ماندند
    orphaned: int = 0      # در snapshot جدید نیستند (حذف نمی‌شوند)
    errors: list[str] = field(default_factory=list)

    def summary(self) -> str:
        return (f"کل: {self.total} · جدید: {self.created} · وصل‌شده‌ی موجود: {self.adopted} · "
                f"به‌روز: {self.updated} · بدون تغییر: {self.unchanged} · محافظت‌شده: {self.protected}")


# ---------------- snapshot ----------------
def clean_name(raw: str) -> str:
    """نام upstream را تمیز می‌کند (چند نام دچار mojibake هستند: «45Ð²Â°»)."""
    s = raw.replace("Ð²Â°", "°").replace("Â°", "°")
    return re.sub(r"\s+", " ", s).strip()


EXTRA_FILE = "extra.json"


def load_extra_snapshot(directory: Path = DATA_DIR) -> list[dict]:
    """Snapshot تکمیلی (منبع دوم با GIF ثابت). اگر فایل نبود خالی برمی‌گردد."""
    path = directory / EXTRA_FILE
    if not path.exists():
        return []
    try:
        extra = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise LibraryError(f"snapshot تکمیلی کتابخانه خوانده نشد: {exc}") from exc
    if not isinstance(extra, list):
        raise LibraryError("snapshot تکمیلی کتابخانه نامعتبر است.")
    return extra


def load_snapshot(directory: Path = DATA_DIR) -> tuple[list[dict], dict]:
    """همه‌ی رکوردهای کتابخانه‌ی پیش‌فرض: عکس فوری اصلی + snapshot تکمیلی با GIF."""
    try:
        records = json.loads((directory / "exercises.json").read_text("utf-8"))
        manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
    except (OSError, ValueError) as exc:
        raise LibraryError(f"snapshot کتابخانه خوانده نشد: {exc}") from exc
    if not isinstance(records, list) or "gif_base_url" not in manifest:
        raise LibraryError("snapshot کتابخانه نامعتبر است.")
    seen = {str(r.get("id")) for r in records}
    extra = [r for r in load_extra_snapshot(directory) if str(r.get("id")) not in seen]
    return records + extra, manifest


def display_name(rec: dict, fa_by_id: dict[str, str]) -> str:
    if rec["id"] in fa_by_id:
        return fa_by_id[rec["id"]]
    name = clean_name(rec["name"])
    return (name[:1].upper() + name[1:])[:120]


def _fa_overlay(records: list[dict]) -> dict[str, str]:
    """id upstream → نام فارسی، برای حرکت‌های پایه‌ی موجود."""
    by_clean = {clean_name(r["name"]).lower(): r["id"] for r in records}
    out = {c["id"]: c["name"] for c in load_curated() if "id" in c}
    for fa, en in SEED_MATCH.items():
        rid = by_clean.get(en.lower())
        if rid:
            out.setdefault(rid, fa)
    return out


def _fields(rec: dict, manifest: dict, fa_by_id: dict[str, str]) -> dict:
    """مقادیر پیش‌فرضِ upstream برای یک رکورد، در قالب ستون‌های Exercise."""
    target = (rec["targetMuscles"] or [""])[0]
    return {
        "name": display_name(rec, fa_by_id),
        "muscle_group": GROUP_MAP.get(target, DEFAULT_GROUP),
        "name_en": clean_name(rec["name"])[:120],
        "equipment": es.equipment_pack(rec["equipment"]),
        "target_muscle": target[:60] or None,
        "secondary_muscles": ", ".join(rec["secondaryMuscles"])[:300] or None,
        "instructions": es.normalize_instructions("\n".join(rec["instructions"])),
        "gif_source_url": _gif_source_url(rec, manifest),
    }


def _gif_source_url(rec: dict, manifest: dict) -> str | None:
    """آدرس GIF: آدرس کامل (snapshot تکمیلی) یا پایه‌ی manifest + نام فایل."""
    gif = rec.get("gif")
    if not gif:
        return None
    if str(gif).startswith(("http://", "https://")):
        return str(gif)
    return manifest["gif_base_url"] + quote(str(gif))


# فیلدهای مالکیتِ upstream ↔ نام پرچم در Exercise.customized
_OWNED = {"name": "name", "muscle_group": "group", "equipment": "equipment", "instructions": "instructions",
          "gif_source_url": "gif"}
_ALWAYS = ("name_en", "target_muscle", "secondary_muscles")  # اطلاعات مرجع؛ ادمین ویرایش نمی‌کند


def _gif_name(url: str | None) -> str:
    return (url or "").rsplit("/", 1)[-1]


async def sync_default_library(session: AsyncSession, records: list[dict] | None = None,
                               manifest: dict | None = None) -> SyncReport:
    """snapshot را با دیتابیس همگام می‌کند. idempotent؛ تغییرات ادمین، حذف‌ها و رسانه‌های ادمین را حفظ می‌کند."""
    if records is None or manifest is None:
        records, manifest = load_snapshot()
    rep = SyncReport(total=len(records))
    fa_by_id = _fa_overlay(records)
    curated = load_curated()
    group_by_id = {c["id"]: c["group"] for c in curated if "id" in c}
    await es.normalize_groups(session)
    central = (await session.execute(select(Exercise).where(Exercise.coach_id.is_(None)))).scalars().all()
    by_source = {e.source_id: e for e in central if e.source == SOURCE}
    unmanaged = {e.name.lower(): e for e in central if e.source is None}   # شامل غیرفعال‌ها
    taken = {e.name.lower() for e in central}
    seen: set[str] = set()

    for rec in records:
        rid = str(rec["id"])
        seen.add(rid)
        want = _fields(rec, manifest, fa_by_id)
        want["muscle_group"] = group_by_id.get(rid, want["muscle_group"])
        ex = by_source.get(rid)
        if ex is None:
            ex = unmanaged.get(want["name"].lower()) or unmanaged.get(want["name_en"].lower())
            if ex is not None:
                _adopt(ex, rid, want)
                unmanaged.pop(ex.name.lower(), None)
                rep.adopted += 1
                continue
            name = want["name"]
            if name.lower() in taken:                # برخورد نام با حرکتی دیگر (نادر): تمایز با شناسه
                name = f"{name} ({rid})"[:120]
            taken.add(name.lower())
            session.add(Exercise(coach_id=None, source=SOURCE, source_id=rid, **{**want, "name": name}))
            rep.created += 1
            continue
        changed, protected = _update(ex, want, taken)
        rep.protected += protected
        rep.updated += bool(changed)
        rep.unchanged += not changed
    rep.orphaned = sum(1 for sid in by_source if sid not in seen)
    await session.flush()
    await _apply_curation(session, curated)
    await es.localize_program_names(session)
    return rep


def _has_admin_content(ex: Exercise) -> bool:
    return bool(ex.customized_fields & {"name", "group", "gif", "equipment", "instructions"} or ex.video_url
                or ex.video_path or ex.video_file_id or ex.image_path or ex.image_file_id or ex.gif_file_id)


def _hide(ex: Exercise) -> None:
    ex.is_archived = True
    ex.mark_customized("catalog")


async def _apply_curation(session: AsyncSession, curated: list[dict]) -> None:
    """فقط منتخب‌ها فعال‌اند. تصمیم ادمین (فعال/غیرفعال‌سازی، ویرایش، رسانه) همیشه مقدم است؛ هیچ ردیفی حذف نمی‌شود."""
    central = (await session.execute(select(Exercise).where(Exercise.coach_id.is_(None)))).scalars().all()
    by_name = {e.name.lower(): e for e in central}
    by_key = {e.source_id: e for e in central if e.source == LOCAL_SOURCE}
    for c in curated:
        if "key" not in c:
            continue
        if c["key"] not in by_key:
            ex = by_name.get(c["name"].lower())
            if ex is None:
                ex = Exercise(coach_id=None, name=c["name"], muscle_group=c["group"], customized="")
                session.add(ex)
                by_name[ex.name.lower()] = ex
            if ex.source is None:
                ex.source, ex.source_id = LOCAL_SOURCE, c["key"]

    wanted = {c["id"]: c for c in curated if "id" in c}
    for ex in central:
        if ex.source != SOURCE:
            continue
        flags = ex.customized_fields
        c = wanted.get(ex.source_id)
        if c is None:
            if not ex.is_archived and "active" not in flags and not _has_admin_content(ex):
                _hide(ex)
            continue
        holder = by_name.get(c["name"].lower())
        if holder is not None and holder is not ex and holder.source is None and not _has_admin_content(ex):
            # حرکت دستیِ هم‌نام از قبل هست: رسانه‌ی پیش‌فرض را به آن می‌دهیم و ردیف تکراری پنهان می‌شود
            if not holder.has_gif and "gif" not in holder.customized_fields:
                holder.gif_source_url = ex.gif_source_url
                holder.equipment = holder.equipment or ex.equipment
            if not ex.is_archived:
                ex.name = f"{c['name']} (کتابخانه)"
                _hide(ex)
        elif "catalog" in flags:        # در نسخه‌ی جدیدِ فهرست منتخب اضافه شده
            ex.is_archived = False
            ex.unmark_customized("catalog")
    await session.flush()


def _adopt(ex: Exercise, rid: str, want: dict) -> None:
    """حرکتِ موجودِ بدون منشأ را به رکورد upstream وصل می‌کند؛ نام/گروه/رسانه‌ی فعلی همان می‌ماند."""
    ex.source, ex.source_id = SOURCE, rid
    for k in _ALWAYS:
        setattr(ex, k, want[k])
    if ex.name != want["name"]:
        ex.mark_customized("name")
    if ex.muscle_group != want["muscle_group"]:
        ex.mark_customized("group")
    if not ex.equipment:
        ex.equipment = want["equipment"]
    if not ex.instructions:
        ex.instructions = want["instructions"]
    if ex.gif_path or ex.gif_file_id:                 # GIF خودِ ادمین از GIF پیش‌فرض مهم‌تر است
        ex.mark_customized("gif")
    else:
        ex.gif_source_url = want["gif_source_url"]


def _update(ex: Exercise, want: dict, taken: set[str]) -> tuple[bool, int]:
    changed, protected, custom = False, 0, ex.customized_fields
    for col, flag in _OWNED.items():
        new, old = want[col], getattr(ex, col)
        if new == old:
            continue
        if flag in custom:
            protected += 1
            continue
        if col == "name":
            if new.lower() in taken:
                continue
            taken.discard(old.lower())
            taken.add(new.lower())
        if col == "gif_source_url" and _gif_name(new) != _gif_name(old):
            # فایل GIF در upstream عوض شده: نسخه‌ی محلیِ قدیمی بی‌اعتبار است و دوباره دانلود می‌شود
            ex.gif_path, ex.gif_size = None, 0
        setattr(ex, col, new)
        changed = True
    for col in _ALWAYS:
        if getattr(ex, col) != want[col]:
            setattr(ex, col, want[col])
            changed = True
    return changed, protected


# ---------------- ذخیره‌ی محلی GIFها ----------------
async def repair_local_gifs(session: AsyncSession, storage: LocalStorage) -> tuple[int, int]:
    """GIFهای محلیِ ناقص (اثر دانلودِ بریده‌ی نسخه‌های قبلی) را پیدا می‌کند.

    GIF پیش‌فرض (دارای آدرس) پاک و دوباره دانلود می‌شود؛ فایلِ آپلودیِ ادمین هرگز پاک نمی‌شود، فقط گزارش می‌شود.
    خروجی: (ترمیم‌شده، خرابِ آپلود ادمین).
    """
    rows = (await session.execute(select(Exercise).where(Exercise.gif_path.is_not(None)))).scalars().all()
    fixed = broken = 0
    for ex in rows:
        if not ex.gif_path.lower().endswith(".gif"):
            continue
        if storage.exists(ex.gif_path) and gif.inspect(storage.read(ex.gif_path)):
            continue
        if ex.gif_source_url:
            storage.delete(ex.gif_path)
            ex.gif_path, ex.gif_size = None, 0
            fixed += 1
        else:
            broken += 1
            log.warning("GIF آپلودشده‌ی ادمین ناقص است و باید دوباره بارگذاری شود | ex=%s", ex.id)
    await session.flush()
    return fixed, broken


Fetch = Callable[[str], Awaitable[bytes]]


async def http_fetch(url: str) -> bytes:
    import aiohttp
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as http:
        async with http.get(url) as resp:
            if resp.status != 200:
                raise LibraryError(f"HTTP {resp.status}")
            # content.read(n) فقط بخشِ رسیده تا آن لحظه را برمی‌گرداند؛ باید تا EOF تکه‌تکه خواند.
            data = bytearray()
            async for chunk in resp.content.iter_chunked(64 * 1024):
                data += chunk
                if len(data) > MAX_GIF_BYTES:
                    raise LibraryError("GIF خیلی بزرگ است")
    return bytes(data)


async def mirror_batch(session: AsyncSession, storage: LocalStorage, fetch: Fetch = http_fetch, *,
                       limit: int = 25, skip_ids: set[int] | None = None, concurrency: int = 5) -> tuple[int, int, int]:
    """حداکثر limit GIF پیش‌فرض را دانلود و ذخیره می‌کند. خروجی: (موفق، ناموفق، باقی‌مانده‌ی تقریبی)."""
    stmt = select(Exercise).where(
        Exercise.coach_id.is_(None), Exercise.is_archived.is_(False), Exercise.gif_source_url.is_not(None),
        Exercise.gif_path.is_(None), Exercise.gif_file_id.is_(None))
    if skip_ids:
        stmt = stmt.where(Exercise.id.not_in(skip_ids))
    rows = (await session.execute(stmt.order_by(Exercise.id).limit(limit + 1))).scalars().all()
    more, rows = len(rows) > limit, rows[:limit]
    sem = asyncio.Semaphore(concurrency)

    async def one(ex: Exercise):
        url = ex.gif_source_url
        async with sem:
            try:
                raw = await fetch(url)
            except Exception as exc:  # noqa: BLE001 (شبکه/HTTP؛ بعداً دوباره تلاش می‌شود)
                return ex, url, None, str(exc)
        return ex, url, raw, None

    ok = bad = 0
    for ex, url, raw, err in await asyncio.gather(*(one(e) for e in rows)):
        if skip_ids is not None:
            skip_ids.add(ex.id)
        if raw is None or gif.inspect(raw) is None:
            bad += 1
            log.warning("ذخیره‌ی GIF ناموفق | ex=%s | %s", ex.id, err or "فایل GIF ناقص یا نامعتبر")
            continue
        await session.refresh(ex)
        if ex.gif_source_url != url or ex.gif_path or ex.gif_file_id:   # ادمین در این فاصله GIF را عوض/حذف کرده
            continue
        rel = storage.new_path(es.FOLDER["gif"], "gif")
        storage.write(rel, raw)
        ex.gif_path, ex.gif_size = rel, len(raw)
        ok += 1
    await session.flush()
    return ok, bad, (limit if more else 0)


async def mirror_in_background(session_factory: async_sessionmaker[AsyncSession], storage: LocalStorage,
                               fetch: Fetch = http_fetch, *, batch: int = 25, pause: float = 0.5) -> int:
    """همه‌ی GIFهای پیش‌فرضِ ذخیره‌نشده را دسته‌دسته می‌گیرد. خطا کل ربات را نمی‌اندازد؛ ناموفق‌ها بار بعد."""
    total, skip = 0, set()
    try:
        while True:
            async with session_factory() as session:
                ok, bad, more = await mirror_batch(session, storage, fetch, limit=batch, skip_ids=skip)
                await session.commit()
            total += ok
            if not more:
                break
            await asyncio.sleep(pause)
    except asyncio.CancelledError:
        raise
    except Exception:  # noqa: BLE001
        log.exception("ذخیره‌ی محلی GIFها متوقف شد")
    if total:
        log.info("%d GIF پیش‌فرض در storage محلی ذخیره شد", total)
    return total


async def mirror_status(session: AsyncSession) -> tuple[int, int]:
    """(تعداد GIF پیش‌فرضِ ذخیره‌شده‌ی محلی، کل GIFهای پیش‌فرضِ فعال)."""
    rows = (await session.execute(select(Exercise.gif_path).where(
        Exercise.coach_id.is_(None), Exercise.is_archived.is_(False), Exercise.gif_source_url.is_not(None)))).all()
    return sum(1 for (p,) in rows if p), len(rows)
