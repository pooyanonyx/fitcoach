"""صفحه‌ی وب فقط‌خواندنیِ لینک عمومی برنامه (/p/<token>)؛ فارسی/راست‌به‌چپ و بدون جاوااسکریپت.

فایل دانلودی ساخته نمی‌شود: فونت و رسانه‌ها از همان وب‌سرور و فقط در چارچوب همین لینک سرو می‌شوند.
شناسه‌ی دیتابیس، توکن حرکت یا داده‌ی کاربر دیگری در صفحه نیست.
"""
from __future__ import annotations

import io
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass
from html import escape
from itertools import groupby

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Exercise, Program
from app.services import exercise_service as es, export_service as ex_svc, gif, library_service
from app.services.storage import LocalStorage

log = logging.getLogger(__name__)

MIME = {"gif": "image/gif", "mp4": "video/mp4", "jpg": "image/jpeg", "png": "image/png"}


@dataclass
class Media:
    kind: str     # gif | mp4 | jpg | png
    data: bytes

def _valid(raw: bytes | None) -> Media | None:
    kind = es.detect_file_type(raw) if raw else None
    if kind not in MIME or (kind == "gif" and gif.inspect(raw) is None):
        return None
    return Media(kind, raw)


async def _load_media(ex: Exercise, storage: LocalStorage, bot: Bot | None,
                     fetch: library_service.Fetch = library_service.http_fetch) -> Media | None:
    """بهترین رسانه‌ی حرکت: GIF (فایل محلی، آدرس کتابخانه، تلگرام)، سپس MP4 و در آخر تصویر."""

    def local(rel: str | None) -> Media | None:
        try:
            return _valid(storage.read(rel)) if rel and storage.exists(rel) else None
        except (OSError, ValueError):
            return None

    async def telegram(file_id: str | None) -> Media | None:
        if not (file_id and bot):
            return None
        try:
            buf = io.BytesIO()
            await bot.download(file_id, destination=buf)
            return _valid(buf.getvalue())
        except Exception as exc:  # noqa: BLE001
            log.warning("دریافت رسانه از تلگرام ناموفق | ex=%s | %s", ex.id, type(exc).__name__)
            return None

    if found := local(ex.gif_path):
        return found
    if ex.gif_source_url:   # GIF پیش‌فرضی که هنوز روی سرور ذخیره نشده
        try:
            if found := _valid(await fetch(ex.gif_source_url)):
                return found
        except Exception as exc:  # noqa: BLE001
            log.warning("دانلود GIF برای صفحه‌ی برنامه ناموفق | ex=%s | %s", ex.id, type(exc).__name__)
    return (await telegram(ex.gif_file_id) or local(ex.video_path) or await telegram(ex.video_file_id)
            or local(ex.image_path) or await telegram(ex.image_file_id))


# رسانه‌ی راه دور (آدرس کتابخانه/تلگرام) کوتاه‌مدت نگه داشته می‌شود تا هر بازدید و هر درخواست Range دوباره دانلود نکند.
CACHE_BYTES = 64 * 1024 * 1024
CACHE_SECONDS = 600
_cache: OrderedDict[tuple, tuple[float, Media]] = OrderedDict()


def _cache_key(ex: Exercise, storage: LocalStorage) -> tuple:
    return (str(storage.root), ex.id, ex.gif_path, ex.gif_source_url, ex.gif_file_id,
            ex.video_path, ex.video_file_id, ex.image_path, ex.image_file_id)


async def load_media(ex: Exercise, storage: LocalStorage, bot: Bot | None,
                     fetch: library_service.Fetch = library_service.http_fetch) -> Media | None:
    key, now = _cache_key(ex, storage), time.monotonic()
    if (hit := _cache.get(key)) and now - hit[0] < CACHE_SECONDS:
        _cache.move_to_end(key)
        return hit[1]
    found = await _load_media(ex, storage, bot, fetch)
    if found and len(found.data) <= CACHE_BYTES // 4:
        _cache[key] = (now, found)
        _cache.move_to_end(key)
        while sum(len(m.data) for _, m in _cache.values()) > CACHE_BYTES:
            _cache.popitem(last=False)
    return found


async def media_kind(ex: Exercise, storage: LocalStorage, bot: Bot | None) -> str | None:
    """نوع رسانه برای ساخت تگ؛ برای فایل محلی فقط سرآیند خوانده می‌شود."""
    def sniff(rel: str | None) -> str | None:
        try:
            if not (rel and storage.exists(rel)):
                return None
            with storage.resolve(rel).open("rb") as fh:
                return es.detect_file_type(fh.read(16))
        except (OSError, ValueError):
            return None

    if kind := sniff(ex.gif_path):
        return kind
    if ex.gif_source_url and not (ex.gif_file_id or ex.has_mp4 or ex.has_image):
        return "gif"     # بدون جایگزین: نیازی به دانلود برای تشخیص نوع نیست
    if not (ex.gif_file_id or ex.gif_source_url):
        if kind := sniff(ex.video_path):
            return kind
        if not ex.video_file_id and (kind := sniff(ex.image_path)):
            return kind
    found = await load_media(ex, storage, bot)     # رسانه‌ی راه دور؛ نوع واقعی از روی محتوا
    return found.kind if found else None


CSS = """
:root{color-scheme:light dark;--bg:#eef2f5;--card:#fff;--ink:#17212b;--soft:#566573;--line:#d8e0e6;--brand:#1b4f72;--accent:#f2b705}
@media (prefers-color-scheme:dark){:root{--bg:#10171e;--card:#19232d;--ink:#e8eef3;--soft:#9fb0bd;--line:#2c3a47;--brand:#245f87}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:Vazirmatn,Tahoma,sans-serif;line-height:1.8}
main,.head>div{max-width:760px;margin:0 auto;padding:0 14px}
.head{background:var(--brand);color:#fff;padding:18px 0 22px;border-bottom:6px solid var(--accent)}
.logo{font-weight:700;font-size:1rem;direction:ltr;text-align:right}
h1{font-size:1.6rem;margin:10px 0 6px;line-height:1.5}
.meta{display:flex;flex-wrap:wrap;gap:2px 20px;margin:0;padding:0;list-style:none}
.plan-note{background:var(--card);border-right:4px solid var(--accent);border-radius:8px;padding:10px 14px;margin:16px 0 0;white-space:pre-wrap}
section>.plan-note{margin:0 0 12px}
section+section{border-top:2px solid var(--line);margin-top:28px}
h2{font-size:1.15rem;margin:24px 0 10px}
article{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;margin-bottom:12px}
h3{display:flex;gap:10px;align-items:flex-start;font-size:1.05rem;margin:0}
.n{flex:none;min-width:32px;height:32px;border-radius:8px;background:var(--brand);color:#fff;text-align:center;line-height:32px}
.tags{color:var(--soft);font-size:.85rem;margin:2px 0 0}
dl{display:grid;grid-template-columns:repeat(3,1fr);margin:12px 0 0;text-align:center;border-block:1px solid var(--line)}
dl div{padding:6px 2px}
dt{color:var(--soft);font-size:.8rem}
dd{margin:0;font-size:1.25rem;font-weight:700;overflow-wrap:anywhere}
.note{margin:10px 0 0;white-space:pre-wrap;overflow-wrap:anywhere}
summary{cursor:pointer;list-style:none;text-align:center;border-radius:10px;padding:10px;margin-top:12px;font-weight:700}
summary::-webkit-details-marker{display:none}
.demo>summary{background:var(--accent);color:#17212b}
.demo[open]>summary .show,.demo:not([open])>summary .hide{display:none}
.how>summary{border:1px solid var(--line)}
summary:focus-visible{outline:3px solid var(--brand);outline-offset:2px}
.stage{background:#fff;border-radius:10px;margin-top:10px;padding:8px;text-align:center}
.stage img,.stage video{max-width:100%;height:auto;vertical-align:middle}
.missing{color:var(--soft);text-align:center;margin:12px 0 0}
a{color:inherit}
ol{margin:8px 0 0;padding-right:22px}
footer{text-align:center;color:var(--soft);padding:20px 0 30px;font-size:.85rem}
@media print{.demo,.how>summary{display:none}article{break-inside:avoid}}
"""


def _fa(value) -> str:
    return escape(ex_svc._fa(value))


def _exercise(n: int, item: ex_svc.ItemView, ex: Exercise | None, media_html: str) -> str:
    tags = []
    if ex:
        tags.append(ex.muscle_group)
        tags += [es.EQUIPMENT_FA.get(k, k) for k in (ex.equipment or "").split("|") if k]
    specs = [(label, value) for label, value in
             (("ست", item.sets), ("تکرار", item.reps), ("استراحت (ثانیه)", item.rest)) if value]
    out = [f'<article><h3><span class="n">{_fa(n)}</span><span dir="auto">{escape(item.name)}</span></h3>']
    if any(tags):
        out.append(f'<p class="tags">{escape("، ".join(t for t in tags if t))}</p>')
    if specs:
        out.append("<dl>" + "".join(f"<div><dt>{k}</dt><dd>{_fa(v)}</dd></div>" for k, v in specs) + "</dl>")
    if item.notes:
        out.append(f'<p class="note" dir="auto">{escape(item.notes)}</p>')
    out.append(media_html)
    if item.url and item.url.lower().startswith(("http://", "https://")):
        out.append(f'<p class="missing"><a href="{escape(item.url)}" rel="noopener noreferrer">ویدئوی آموزشی '
                   '(نیاز به اینترنت)</a></p>')
    steps = [s.strip() for s in ((ex.instructions if ex else None) or "").splitlines() if s.strip()]
    if steps:
        out.append('<details class="how"><summary>روش اجرا</summary><ol>'
                   + "".join(f'<li dir="auto">{escape(s)}</li>' for s in steps) + "</ol></details>")
    out.append("</article>")
    return "".join(out)


def _demo(name: str, src: str, kind: str) -> str:
    tag = (f'<video src="{src}" autoplay loop muted playsinline controls preload="none"></video>'
           if kind == "mp4" else f'<img src="{src}" alt="{escape(name)}" loading="lazy">')
    what = "تصویر" if kind in ("jpg", "png") else "حرکت"
    return (f'<details class="demo"><summary><span class="show">▶ نمایش {what}</span>'
            f'<span class="hide">بستن</span></summary><div class="stage">{tag}</div></details>')


def _font_faces() -> str:
    return "".join(
        f"@font-face{{font-family:Vazirmatn;font-weight:{weight};font-display:swap;"
        f"src:url(fonts/{name}) format('truetype')}}"
        for weight, name in ((400, "Vazirmatn-Regular.ttf"), (700, "Vazirmatn-Bold.ttf")))


async def render(session: AsyncSession, storage: LocalStorage, program: Program, token: str,
                 bot: Bot | None = None) -> str:
    view = await ex_svc.build_view(session, storage, program)
    exercises = [i.source.exercise for i in view.items]
    kinds: dict[int, str | None] = {}
    cards = []
    for index, (item, ex) in enumerate(zip(view.items, exercises), 1):
        kind = None
        if ex:
            if ex.id not in kinds:
                kinds[ex.id] = await media_kind(ex, storage, bot)
            kind = kinds[ex.id]
        block = (_demo(item.name, f"{token}/m/{index}", kind) if kind
                 else '<p class="missing">نمایش حرکت برای این تمرین در دسترس نیست.</p>')
        cards.append((item, _exercise(item.number, item, ex, block)))

    parts = []
    for _, group in groupby(cards, key=lambda c: c[0].group_id):
        rows = list(group)
        first = rows[0][0]
        note = f'<p class="plan-note" dir="auto">{escape(first.group_notes)}</p>' if first.group_notes else ""
        parts.append(f'<section><h2 dir="auto">{escape(first.group or "حرکات تمرین")}</h2>{note}'
                     + "".join(c for _, c in rows) + "</section>")
    meta = [f"مربی: {view.coach_name}"] + ([f"ورزشکار: {view.athlete_name}"] if view.athlete_name else [])
    if view.athlete_details:
        meta.append(f"مشخصات: {view.athlete_details}")
    meta.append(f"تاریخ: {ex_svc._fa(view.date)}")
    return (
        '<!doctype html>\n<html lang="fa" dir="rtl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src 'self'; "
        "media-src 'self'; font-src 'self'; style-src 'unsafe-inline'; base-uri 'none'\">"
        f"<title>{escape(view.title)}</title><style>{_font_faces()}{CSS}</style></head><body>"
        '<header class="head"><div><div class="logo">FitCoach</div>'
        f'<h1 dir="auto">{escape(view.title)}</h1><ul class="meta">'
        + "".join(f"<li>{escape(m)}</li>" for m in meta) + "</ul></div></header><main>"
        + (f'<p class="plan-note" dir="auto">{escape(view.notes)}</p>' if view.notes else "")
        + "".join(parts) + "</main><footer>ساخته‌شده با FitCoach</footer></body></html>")
