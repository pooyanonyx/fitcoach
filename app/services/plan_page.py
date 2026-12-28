"""صفحه‌ی وب فقط‌خواندنیِ لینک عمومی برنامه (/p/<token>)؛ فارسی/راست‌به‌چپ.

صفحه‌ها همیشه با هویت رسمی FitCoach (لوگو، رنگ، فونت و اطلاعات تماس مرکزی) نمایش داده می‌شوند.
فایل دانلودی ساخته نمی‌شود: فونت و رسانه‌ها از همان وب‌سرور و فقط در چارچوب همین لینک سرو می‌شوند.
شناسه‌ی دیتابیس، توکن حرکت یا داده‌ی کاربر دیگری در صفحه نیست.
"""
from __future__ import annotations

import io
import logging
import time
from collections import OrderedDict
from dataclasses import dataclass
import re
from html import escape
from itertools import groupby

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Exercise, Program
from app.services import (
    exercise_service as es, export_service as ex_svc, gif, library_service, nutrition_service,
    settings_service as cfg,
)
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
/* FitCoach public pages: official brand palette, typography and mobile-first layout. */
:root{color-scheme:light;--bg:#f3f5f7;--card:#fff;--card2:#f7f9fb;--ink:#101828;--soft:#5d6b7e;--line:#e4e8ee;
  --brand:#0f766e;--brand2:#0e8f9a;--brandSoft:#e6f4f2;--brandInk:#fff;--accent:#f2b705;
  --ok:#15803d;--okBg:#e4f7ea;--warn:#a14c07;--warnBg:#fef3d6;--shadow:0 1px 2px rgba(16,24,40,.06);
  --shadowLg:0 10px 30px -12px rgba(16,24,40,.18);--ease:cubic-bezier(.22,.68,0,1)}
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#0b1220;--card:#121c2f;--card2:#18243a;
  --ink:#e8eef7;--soft:#9aa9be;--line:#263652;--brandSoft:#123b3d;--brandInk:#04221f;
  --okBg:#103a23;--warnBg:#3a2a08;--shadow:0 1px 2px rgba(0,0,0,.4);--shadowLg:0 14px 34px -14px rgba(0,0,0,.6)}}
*,*::before,*::after{box-sizing:border-box}
html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--ink);font-family:Vazirmatn,Tahoma,system-ui,sans-serif;line-height:1.8;
  font-variant-numeric:tabular-nums;overflow-x:clip}
.shell{max-width:820px;margin:0 auto;padding:0 16px}
a{color:inherit}
[hidden]{display:none!important}
.ico{width:18px;height:18px;flex:none;vertical-align:middle}
/* header */
.head{position:relative;background:linear-gradient(135deg,var(--brand),var(--brand2));color:#fff;
  padding:20px 0 24px;overflow:hidden}
.head::after{content:"";position:absolute;inset:auto -60px -120px auto;width:280px;height:280px;border-radius:50%;
  background:rgba(255,255,255,.06);pointer-events:none}
.head-in{position:relative;z-index:1}
.brand-row{display:flex;align-items:center;gap:12px;min-width:0}
.brand-logo{width:52px;height:52px;flex:0 0 52px;border-radius:14px;background:#fff;object-fit:contain;padding:5px;
  box-shadow:0 4px 14px rgba(0,0,0,.18)}
.brand-text{min-width:0;flex:1}
.brand-name{font-size:1.2rem;font-weight:800;line-height:1.3;direction:ltr;text-align:right}
.brand-sub{font-size:.82rem;opacity:.9;margin-top:1px}
.head h1{font-size:1.5rem;line-height:1.5;margin:16px 0 6px;overflow-wrap:anywhere}
.meta{display:flex;flex-wrap:wrap;gap:4px 16px;margin:0;padding:0;list-style:none;font-size:.84rem;opacity:.94}
.contacts{display:flex;flex-wrap:wrap;gap:6px;margin:14px 0 0;padding:0;list-style:none}
.contacts a{display:inline-flex;align-items:center;gap:5px;background:rgba(255,255,255,.14);color:#fff;
  text-decoration:none;border:1px solid rgba(255,255,255,.26);border-radius:99px;padding:4px 11px;
  font-size:.8rem;font-weight:600;transition:background .15s}
.contacts a:hover,.contacts a:focus-visible{background:rgba(255,255,255,.26);outline:2px solid #fff;outline-offset:1px}
.contacts .ico{width:14px;height:14px}
/* main */
main{padding-top:16px;padding-bottom:26px}
.plan-note{background:var(--card);border:1px solid var(--line);border-right:4px solid var(--brand);
  border-radius:12px;padding:11px 14px;margin:14px 0 0;white-space:pre-wrap;overflow-wrap:anywhere;
  box-shadow:var(--shadow)}
main .plan-note{margin:0 0 14px}
h2{font-size:1.12rem;margin:24px 0 10px;display:flex;align-items:center;gap:8px}
h2::before{content:"";width:4px;height:1.05em;border-radius:99px;background:var(--brand);flex:none}
section+section{margin-top:22px}
article{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px;margin-bottom:12px;
  box-shadow:var(--shadow)}
article h3{display:flex;gap:10px;align-items:flex-start;font-size:1.02rem;margin:0;line-height:1.6}
.n{flex:none;min-width:32px;height:32px;border-radius:10px;background:var(--brand);color:var(--brandInk);
  text-align:center;line-height:32px;font-weight:800;font-size:.9rem}
.tags{color:var(--soft);font-size:.84rem;margin:4px 0 0}
dl{display:grid;grid-template-columns:repeat(3,1fr);margin:12px 0 0;text-align:center;
  border-top:1px solid var(--line);border-bottom:1px solid var(--line);background:var(--card2);border-radius:10px}
dl div{padding:7px 2px}
dt{color:var(--soft);font-size:.78rem}
dd{margin:0;font-size:1.12rem;font-weight:800;overflow-wrap:anywhere}
.note{margin:10px 0 0;white-space:pre-wrap;overflow-wrap:anywhere}
.missing{color:var(--soft);text-align:center;margin:12px 0 0;font-size:.9rem}
/* collapsible demo / instructions */
details.demo{margin-top:10px}
details.how{margin-top:8px}
summary{cursor:pointer;list-style:none;border-radius:11px;padding:9px 12px;font-weight:700;font-size:.9rem;
  text-align:center;transition:background .15s,transform .12s}
summary::-webkit-details-marker{display:none}
summary:focus-visible{outline:3px solid var(--brand);outline-offset:2px}
.demo>summary{background:linear-gradient(135deg,var(--brand),var(--brand2));color:#fff;border:1px solid transparent;
  box-shadow:0 6px 16px -4px var(--brand);font-weight:800;padding:10px 14px}
.demo>summary:hover{filter:brightness(.9)}
.demo[open]>summary .show,.demo:not([open])>summary .hide{display:none}
.demo[open]>summary{background:linear-gradient(135deg,var(--brand),var(--brand2));color:#fff}
.how>summary{border:1px solid var(--line);background:var(--card2);color:var(--soft);text-align:right}
.how[open]>summary{border-radius:11px 11px 0 0}
.how ol{margin:0;padding:12px 30px 12px 14px;border:1px solid var(--line);border-top:0;
  border-radius:0 0 11px 11px;background:var(--card2);font-size:.9rem}
.how li{margin-bottom:4px}
.stage{background:#fff;border-radius:12px;margin-top:10px;padding:10px;text-align:center;border:1px solid var(--line)}
.stage img,.stage video{max-width:100%;height:auto;vertical-align:middle;border-radius:8px}
/* tabs (regular plan) */
.tab-radio{position:absolute;opacity:0;width:1px;height:1px;overflow:hidden;pointer-events:none}
.tabs{position:sticky;top:0;z-index:5;display:flex;gap:6px;margin:0 -4px 14px;padding:10px 4px;background:var(--bg)}
.tabs label{flex:1;min-width:0;text-align:center;padding:10px 8px;border-radius:12px;border:1px solid var(--line);
  background:var(--card);color:var(--ink);font-weight:700;cursor:pointer;user-select:none;font-size:.94rem;
  transition:background .18s,color .18s,border-color .18s}
#tab-workout:checked~.tabs label[for=tab-workout],#tab-nutrition:checked~.tabs label[for=tab-nutrition]{
  background:var(--brand);color:var(--brandInk);border-color:transparent;box-shadow:0 4px 12px -6px var(--brand)}
#tab-workout:focus-visible~.tabs label[for=tab-workout],#tab-nutrition:focus-visible~.tabs label[for=tab-nutrition]{
  outline:3px solid var(--accent);outline-offset:2px}
.panel-workout,.panel-nutrition{display:none}
#tab-workout:checked~.panel-workout,#tab-nutrition:checked~.panel-nutrition{display:block;
  animation:fadeUp .2s var(--ease)}
@keyframes fadeUp{from{opacity:0;transform:translateY(4px)}to{opacity:1;transform:none}}
/* nutrition */
.nutr-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 12px}
.nutr-head h2{margin:0}
.badge{display:inline-flex;align-items:center;gap:4px;padding:3px 10px;border-radius:99px;background:var(--brandSoft);
  color:var(--brand);font-size:.78rem;font-weight:700;white-space:nowrap}
.targets{display:grid;grid-template-columns:repeat(auto-fit,minmax(106px,1fr));gap:8px;margin:0 0 14px;
  border:0;background:none;text-align:center}
.targets div{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:9px;box-shadow:var(--shadow)}
.targets dt{color:var(--soft);font-size:.76rem}
.targets dd{margin:2px 0 0;font-weight:800;font-size:1.02rem}
.nutr-note{background:var(--card);border:1px solid var(--line);border-right:4px solid var(--brand);
  border-radius:12px;padding:10px 14px;margin:0 0 12px;box-shadow:var(--shadow)}
.nutr-note h3{font-size:.88rem;color:var(--soft);margin:0 0 4px}
.nutr-note p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
.meal article{background:var(--card2);border:1px solid var(--line);border-radius:14px;padding:13px;
  margin-bottom:12px;box-shadow:none}
.meal h3{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 4px}
.meal .time{color:var(--soft);font-size:.8rem;font-weight:400}
.meal .meal-note{color:var(--soft);font-size:.86rem;margin:0 0 8px;white-space:pre-wrap}
.foods{width:100%;border-collapse:collapse;font-size:.84rem}
.foods th{background:var(--brand);color:var(--brandInk);padding:7px 4px;font-weight:700}
.foods thead th:first-child{border-radius:0 8px 0 0}
.foods thead th:last-child{border-radius:8px 0 0 0}
.foods td{padding:7px 4px;border-bottom:1px solid var(--line);text-align:center;vertical-align:top}
.foods td:first-child,.foods th:first-child{text-align:right}
.foods .sub{display:block;color:var(--soft);font-size:.76rem;margin-top:2px}
.foods tfoot td{font-weight:800;background:var(--card2);border-bottom:0}
.table-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch;border-radius:10px}
/* footer */
.site-footer{text-align:center;color:var(--soft);padding:8px 16px 34px;font-size:.8rem}
.site-footer .foot-brand{display:inline-flex;align-items:center;gap:6px;font-weight:700;color:var(--brand)}
.site-footer .foot-brand .ico{width:16px;height:16px}
@media (max-width:420px){
  .shell{padding:0 12px}
  .head{padding:16px 0 20px}
  .head h1{font-size:1.3rem}
  .brand-logo{width:46px;height:46px;flex-basis:46px;padding:4px;border-radius:12px}
  .foods{font-size:.76rem}
  .foods th,.foods td{padding:5px 3px}
  article{padding:12px}
}
@media print{
  .demo,.how>summary,.tabs,.site-footer{display:none}
  article{break-inside:avoid;box-shadow:none}
  .panel-workout,.panel-nutrition{display:block!important}
  body{background:#fff}
}
@media (prefers-reduced-motion:reduce){
  html{scroll-behavior:auto}
  *,*::before,*::after{animation:none!important;transition:none!important}
}
"""

_ICON_PATHS = {
    "phone": '<path d="M5 3.5h3l1.5 4-2 1.5a12 12 0 0 0 5.5 5.5l1.5-2 4 1.5v3a2 2 0 0 1-2.2 2A16.5 16.5 0 0 1 3 5.7 2 2 0 0 1 5 3.5z"/>',
    "telegram": '<path d="M21 4 3 11l5 2 2 6 3-4 5 4z"/><path d="m8 13 9-6-7 8"/>',
    "instagram": '<rect x="3.5" y="3.5" width="17" height="17" rx="5"/><circle cx="12" cy="12" r="4"/><circle cx="17.2" cy="6.8" r=".8" fill="currentColor"/>',
    "dumbbell": '<path d="M6.5 6.5v11M3 9v6M17.5 6.5v11M21 9v6M6.5 12h11"/>',
    "food": '<path d="M4 11h16a8 8 0 0 1-16 0z"/><path d="M9 7c0-2 1-3 2-4M13 7c0-2 1-3 2-4"/><path d="M9 19h6"/>',
    "clock": '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3.5 2"/>',
    "chevron-right": '<path d="m9 5 7 7-7 7"/>',
    "chevron-left": '<path d="m15 5-7 7 7 7"/>',
    "shield": '<path d="M12 3 4.5 6v5.5c0 4.4 3 8 7.5 9.5 4.5-1.5 7.5-5.1 7.5-9.5V6z"/><path d="m9 12 2 2 4-4"/>',
}


def icon(name: str) -> str:
    path = _ICON_PATHS.get(name, _ICON_PATHS["shield"])
    return (f'<svg class="ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" '
            f'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{path}</svg>')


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


def _num(value) -> str:
    if value is None or value == "":
        return "—"
    num = float(value)
    return _fa(str(int(num)) if num.is_integer() else f"{num:.1f}")


def _nutrition_html(n, *, wrap: bool = True, heading: bool = True) -> str:
    """بخش «برنامه غذایی» صفحه‌ی عمومی: اهداف، راهنماها، وعده‌ها و جمع درشت‌مغذی‌ها."""
    data = nutrition_service.as_dict(n)
    inner = []
    has_data = bool(data) and bool(
        data["title"] or data["goal"] or data["meals"] or data["guidelines"]
        or data["allergies"] or data["supplements"] or data["daily_calories"] is not None
        or data["protein_g"] is not None or data["carbs_g"] is not None
        or data["fat_g"] is not None or data["water_ml"] is not None)
    if not has_data:
        empty = ('<p class="missing">برای این برنامه هنوز برنامه‌ی غذایی ثبت نشده است.</p>' if not heading
                 else '<section><h2>برنامه غذایی</h2>'
                      '<p class="missing">برای این برنامه هنوز برنامه‌ی غذایی ثبت نشده است.</p></section>')
        return f'<div class="panel-nutrition">{empty}</div>' if wrap else empty
    if heading:
        head = f'<div class="nutr-head"><h2 dir="auto">{escape(data["title"] or "برنامه‌ی غذایی")}</h2>'
        if data["goal_label"]:
            head += f'<span class="badge">{escape(data["goal_label"])}</span>'
        head += '</div>'
        inner.append(head)
    elif data["goal_label"]:
        inner.append(f'<p><span class="badge">{escape(data["goal_label"])}</span></p>')
    targets = [(label, value) for label, value in (
        ("کالری هدف", _num(data["daily_calories"]) if data["daily_calories"] is not None else ""),
        ("پروتئین", f'{_num(data["protein_g"])} گرم' if data["protein_g"] is not None else ""),
        ("کربوهیدرات", f'{_num(data["carbs_g"])} گرم' if data["carbs_g"] is not None else ""),
        ("چربی", f'{_num(data["fat_g"])} گرم' if data["fat_g"] is not None else ""),
        ("فیبر", f'{_num(data["fiber_g"])} گرم' if data["fiber_g"] is not None else ""),
        ("آب", f'{_num(data["water_ml"])} میلی‌لیتر' if data["water_ml"] is not None else ""),
        ("کالری اقلام", _num(data["totals"]["calories"])),
        ("پروتئین اقلام", f'{_num(data["totals"]["protein_g"])} گرم'),
    ) if value]
    if targets:
        inner.append('<dl class="targets">' + "".join(
            f'<div><dt>{label}</dt><dd>{value}</dd></div>' for label, value in targets) + "</dl>")
    for key, label in (("guidelines", "نکات و توصیه‌ها"), ("allergies", "حساسیت‌ها و محدودیت‌ها"),
                       ("supplements", "مکمل‌ها و زمان مصرف")):
        if data[key]:
            inner.append(f'<div class="nutr-note"><h3>{label}</h3><p dir="auto">{escape(data[key])}</p></div>')
    if data["meals"]:
        inner.append('<section class="meal"><h2>وعده‌های غذایی</h2>')
        for idx, meal in enumerate(data["meals"], 1):
            title = f'<span class="n">{_num(idx)}</span><span dir="auto">{escape(meal["title"])}</span>'
            if meal["time"]:
                title += f'<span class="time">ساعت {_fa(meal["time"])}</span>'
            inner.append(f'<article><h3>{title}</h3>')
            if meal["notes"]:
                inner.append(f'<p class="meal-note" dir="auto">{escape(meal["notes"])}</p>')
            if meal["items"]:
                rows = []
                for it in meal["items"]:
                    extra = ""
                    if it["substitute"]:
                        extra += f'<span class="sub" dir="auto">جایگزین: {escape(it["substitute"])}</span>'
                    if it["notes"]:
                        extra += f'<span class="sub" dir="auto">{escape(it["notes"])}</span>'
                    rows.append(
                        f'<tr><td><span dir="auto">{escape(it["food_name"])}</span>{extra}</td>'
                        f'<td dir="auto">{escape(it["amount"]) or "—"}</td>'
                        f'<td>{_num(it["calories"]) if it["calories"] is not None else "—"}</td>'
                        f'<td>{_num(it["protein_g"]) if it["protein_g"] is not None else "—"}</td>'
                        f'<td>{_num(it["carbs_g"]) if it["carbs_g"] is not None else "—"}</td>'
                        f'<td>{_num(it["fat_g"]) if it["fat_g"] is not None else "—"}</td></tr>')
                totals = meal["totals"]
                rows.append(
                    f'<tr><td>جمع وعده</td><td></td><td>{_num(totals["calories"])}</td>'
                    f'<td>{_num(totals["protein_g"])}</td><td>{_num(totals["carbs_g"])}</td>'
                    f'<td>{_num(totals["fat_g"])}</td></tr>')
                inner.append('<div class="table-scroll"><table class="foods"><thead><tr>'
                             '<th>ماده غذایی</th><th>مقدار</th><th>کالری</th><th>پروتئین</th>'
                             '<th>کربوهیدرات</th><th>چربی</th></tr></thead><tbody>'
                             + "".join(rows[:-1]) + '</tbody><tfoot>' + rows[-1] + '</tfoot></table></div>')
            elif meal["notes"]:
                pass
            else:
                inner.append('<p class="missing">غذایی برای این وعده ثبت نشده است.</p>')
            inner.append('</article>')
        inner.append('</section>')
    body = "".join(inner)
    return f'<div class="panel-nutrition">{body}</div>' if wrap else body


async def contacts_html(session: AsyncSession) -> str:
    """Official FitCoach contact details from central admin settings (never coach-owned)."""
    phone = str(await cfg.get_value(session, "official_phone") or "").strip()
    telegram = str(await cfg.get_value(session, "official_telegram") or "").strip().lstrip("@")
    instagram = str(await cfg.get_value(session, "official_instagram") or "").strip().lstrip("@")
    rows: list[str] = []
    if phone:
        digits = re.sub(r"[^0-9+]", "", phone)
        rows.append(f'<li><a href="tel:{escape(digits)}">{icon("phone")}'
                    f'<bdi dir="ltr">{escape(phone)}</bdi></a></li>')
    if telegram:
        user = escape(telegram)
        rows.append(f'<li><a href="https://t.me/{user}" rel="noopener noreferrer" target="_blank">'
                    f'{icon("telegram")}<bdi dir="ltr">@{user}</bdi></a></li>')
    if instagram:
        user = escape(instagram)
        rows.append(f'<li><a href="https://instagram.com/{user}" rel="noopener noreferrer" target="_blank">'
                    f'{icon("instagram")}<bdi dir="ltr">@{user}</bdi></a></li>')
    return f'<ul class="contacts">{"".join(rows)}</ul>' if rows else ""


def brand_header(token: str, *, subtitle: str, title: str, meta_html: str, contacts: str,
                 extra_html: str = "") -> str:
    return (
        '<header class="head"><div class="shell head-in">'
        '<div class="brand-row">'
        f'<img class="brand-logo" src="{token}/logo" alt="FitCoach" width="52" height="52">'
        '<div class="brand-text"><div class="brand-name" dir="ltr">FitCoach</div>'
        f'<div class="brand-sub">{escape(subtitle)}</div></div></div>'
        f'<h1 dir="auto">{title}</h1>'
        + (f'<ul class="meta">{meta_html}</ul>' if meta_html else "")
        + contacts + extra_html + '</div></header>'
    )


def footer_html() -> str:
    return (f'<footer class="site-footer"><span class="foot-brand">{icon("shield")}'
            '<span>FitCoach · همراه تمرین شما</span></span></footer>')


def page_shell(*, title: str, body_class: str, header: str, main: str, script: bool = False,
               extra_css: str = "") -> str:
    csp = ("default-src 'none'; img-src 'self'; media-src 'self'; font-src 'self'; "
           "style-src 'unsafe-inline'; base-uri 'none'"
           + ("; script-src 'self'" if script else ""))
    script_tag = '<script src="/p/public.js" defer></script>' if script else ""
    return (
        '<!doctype html>\n<html lang="fa" dir="rtl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta http-equiv="Content-Security-Policy" content="{csp}">'
        f'<meta name="theme-color" content="#0f766e">'
        f'<title>{escape(title)}</title><style>{_font_faces()}{CSS}{extra_css}</style></head>'
        f'<body class="{body_class}">'
        + header
        + f'<main class="shell">{main}</main>'
        + footer_html() + script_tag + '</body></html>'
    )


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
    if not parts:
        parts.append('<section><h2>حرکات تمرین</h2>'
                     '<p class="missing">برای این برنامه هنوز حرکتی ثبت نشده است.</p></section>')
    nutrition = await nutrition_service.current(session, program.id)
    nutrition_html = _nutrition_html(nutrition)
    contacts = await contacts_html(session)
    meta = ([f"ورزشکار: {view.athlete_name}"] if view.athlete_name else [])
    if view.athlete_details:
        meta.append(f"مشخصات: {view.athlete_details}")
    meta.append(f"تاریخ: {ex_svc._fa(view.date)}")
    meta_html = "".join(f"<li>{escape(m)}</li>" for m in meta)
    header = brand_header(token, subtitle="برنامه‌ی تمرینی و غذایی", title=escape(view.title),
                          meta_html=meta_html, contacts=contacts)
    main = (
        '<input class="tab-radio" type="radio" name="ptab" id="tab-workout" checked>'
        '<input class="tab-radio" type="radio" name="ptab" id="tab-nutrition">'
        '<div class="tabs" role="tablist"><label for="tab-workout">برنامه تمرینی</label>'
        '<label for="tab-nutrition">برنامه غذایی</label></div>'
        '<div class="panel-workout">'
        + (f'<p class="plan-note" dir="auto">{escape(view.notes)}</p>' if view.notes else "")
        + "".join(parts) + "</div>" + nutrition_html
    )
    return page_shell(title=view.title, body_class="plan-page", header=header, main=main)
