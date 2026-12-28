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
import re
from html import escape
from itertools import groupby

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, Exercise, Program
from app.services import branding, exercise_service as es, export_service as ex_svc, gif, library_service, nutrition_service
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
.tab-radio{position:absolute;opacity:0;width:1px;height:1px;overflow:hidden;pointer-events:none}
.tabs{position:sticky;top:0;z-index:3;display:flex;gap:8px;margin:0 0 14px;padding:10px 0;background:var(--bg)}
.tabs label{flex:1;min-width:0;text-align:center;padding:10px 8px;border-radius:10px;border:1px solid var(--line);
  background:var(--card);color:var(--ink);font-weight:700;cursor:pointer;user-select:none;font-size:.95rem}
#tab-workout:checked~.tabs label[for=tab-workout],#tab-nutrition:checked~.tabs label[for=tab-nutrition]{
  background:var(--brand);color:#fff;border-color:transparent}
#tab-workout:focus-visible~.tabs label[for=tab-workout],#tab-nutrition:focus-visible~.tabs label[for=tab-nutrition]{
  outline:3px solid var(--accent);outline-offset:2px}
.panel-workout,.panel-nutrition{display:none}
#tab-workout:checked~.panel-workout,#tab-nutrition:checked~.panel-nutrition{display:block}
.nutr-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 12px}
.nutr-head h2{margin:0}
.badge{display:inline-block;padding:2px 10px;border-radius:99px;background:var(--brand);color:#fff;font-size:.8rem}
.targets{display:grid;grid-template-columns:repeat(auto-fit,minmax(105px,1fr));gap:8px;margin:0 0 14px}
.targets div{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px;text-align:center}
.targets dt{color:var(--soft);font-size:.78rem}
.targets dd{margin:2px 0 0;font-weight:700;font-size:1.05rem}
.nutr-note{background:var(--card);border-right:4px solid var(--brand);border-radius:8px;padding:10px 14px;margin:0 0 12px}
.nutr-note h3{font-size:.9rem;color:var(--soft);margin:0 0 4px}
.nutr-note p{margin:0;white-space:pre-wrap;overflow-wrap:anywhere}
.meal article{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:14px;margin-bottom:12px}
.meal h3{display:flex;flex-wrap:wrap;gap:8px;align-items:center;margin:0 0 4px}
.meal .time{color:var(--soft);font-size:.82rem;font-weight:400}
.meal .meal-note{color:var(--soft);font-size:.88rem;margin:0 0 8px;white-space:pre-wrap}
.foods{width:100%;border-collapse:collapse;font-size:.86rem}
.foods th{background:var(--brand);color:#fff;padding:6px 4px;font-weight:700}
.foods td{padding:6px 4px;border-bottom:1px solid var(--line);text-align:center;vertical-align:top}
.foods td:first-child,.foods th:first-child{text-align:right}
.foods .sub{display:block;color:var(--soft);font-size:.78rem;margin-top:2px}
.foods tfoot td{font-weight:700;background:var(--card);border-bottom:0}
.table-scroll{overflow-x:auto;-webkit-overflow-scrolling:touch}
@media (max-width:420px){.foods{font-size:.78rem}.foods th,.foods td{padding:5px 3px}}
@media print{.demo,.how>summary{display:none}article{break-inside:avoid}.tabs{display:none}
  .panel-workout,.panel-nutrition{display:block!important}}
/* FitCoach brand layer: same palette as the Mini App, plus coach branding. */
:root{color-scheme:light;--bg:#f3f5f7;--card:#fff;--ink:#101828;--soft:#5d6b7e;--line:#e4e8ee;--brand:#0f766e;--brand2:#0e8f9a;--brandSoft:#e6f4f2;--brandInk:#fff}
@media (prefers-color-scheme:dark){:root{--bg:#0b1220;--card:#121c2f;--ink:#e8eef7;--soft:#9aa9be;--line:#263652;--brandSoft:#123b3d;--brandInk:#04221f}}
.head{background:linear-gradient(135deg,var(--brand),var(--brand2));border-bottom:0;padding:16px 0 20px}
.coach-top{display:flex;align-items:center;gap:12px;min-width:0}
.brand-logo{width:52px;height:52px;flex:0 0 52px;border-radius:14px;background:#fff;object-fit:contain;padding:5px;box-shadow:0 2px 8px rgba(0,0,0,.12)}
.fc-logo{width:46px;height:46px;flex:0 0 46px;border-radius:14px;background:rgba(255,255,255,.16);display:grid;place-items:center;color:#fff}
.fc-logo svg{width:30px;height:30px}
.brand-text{min-width:0;flex:1}
.brand-name{font-size:1.15rem;font-weight:800;line-height:1.5;overflow-wrap:anywhere}
.brand-sub{font-size:.82rem;opacity:.88}
.brand-owner{flex:none;font-size:.72rem;font-weight:700;background:rgba(255,255,255,.16);border-radius:99px;padding:2px 9px;white-space:nowrap}
h1{font-size:1.45rem;margin:14px 0 4px}
.meta{font-size:.84rem;opacity:.92}
.contacts{display:flex;flex-wrap:wrap;gap:6px;margin:12px 0 0;padding:0;list-style:none}
.contacts a{display:inline-flex;align-items:center;gap:4px;background:rgba(255,255,255,.14);border:1px solid rgba(255,255,255,.28);color:#fff;text-decoration:none;border-radius:99px;padding:3px 11px;font-size:.8rem;font-weight:600}
.plan-note{border-right-color:var(--brand)}
h2{font-size:1.12rem;margin:22px 0 10px}
article{border-radius:16px;box-shadow:0 1px 2px rgba(16,24,40,.06)}
.n{background:var(--brand);color:#fff}
.tabs label{border-radius:12px}
#tab-workout:checked~.tabs label[for=tab-workout],#tab-nutrition:checked~.tabs label[for=tab-nutrition]{background:var(--brand);color:#fff}
.demo>summary{background:var(--brand);color:#fff}
.nutr-note{border-right-color:var(--brand)}
.badge{background:var(--brand);color:#fff}
.foods th{background:var(--brand);color:#fff}
footer{display:flex;align-items:center;justify-content:center;gap:6px;font-size:.8rem}
footer svg{width:16px;height:16px;color:var(--brand)}
@media (prefers-color-scheme:dark){.tabs label{background:var(--card);color:var(--ink)}}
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


def _num(value) -> str:
    if value is None or value == "":
        return "—"
    num = float(value)
    return _fa(str(int(num)) if num.is_integer() else f"{num:.1f}")


def _nutrition_html(n) -> str:
    """بخش «برنامه غذایی» صفحه‌ی عمومی: اهداف، راهنماها، وعده‌ها و جمع درشت‌مغذی‌ها."""
    data = nutrition_service.as_dict(n)
    if not data or not (data["title"] or data["goal"] or data["meals"] or data["guidelines"]
                        or data["allergies"] or data["supplements"] or data["daily_calories"] is not None
                        or data["protein_g"] is not None or data["carbs_g"] is not None
                        or data["fat_g"] is not None or data["water_ml"] is not None):
        return ('<div class="panel-nutrition"><section><h2>برنامه غذایی</h2>'
                '<p class="missing">برای این برنامه هنوز برنامه‌ی غذایی ثبت نشده است.</p></section></div>')
    out = ['<div class="panel-nutrition">']
    head = f'<div class="nutr-head"><h2 dir="auto">{escape(data["title"] or "برنامه‌ی غذایی")}</h2>'
    if data["goal_label"]:
        head += f'<span class="badge">{escape(data["goal_label"])}</span>'
    head += '</div>'
    out.append(head)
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
        out.append('<dl class="targets">' + "".join(
            f'<div><dt>{label}</dt><dd>{value}</dd></div>' for label, value in targets) + "</dl>")
    for key, label in (("guidelines", "نکات و توصیه‌ها"), ("allergies", "حساسیت‌ها و محدودیت‌ها"),
                       ("supplements", "مکمل‌ها و زمان مصرف")):
        if data[key]:
            out.append(f'<div class="nutr-note"><h3>{label}</h3><p dir="auto">{escape(data[key])}</p></div>')
    if data["meals"]:
        out.append('<section class="meal"><h2>وعده‌های غذایی</h2>')
        for idx, meal in enumerate(data["meals"], 1):
            title = f'<span class="n">{_num(idx)}</span><span dir="auto">{escape(meal["title"])}</span>'
            if meal["time"]:
                title += f'<span class="time">ساعت {_fa(meal["time"])}</span>'
            out.append(f'<article><h3>{title}</h3>')
            if meal["notes"]:
                out.append(f'<p class="meal-note" dir="auto">{escape(meal["notes"])}</p>')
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
                out.append('<div class="table-scroll"><table class="foods"><thead><tr>'
                           '<th>ماده غذایی</th><th>مقدار</th><th>کالری</th><th>پروتئین</th>'
                           '<th>کربوهیدرات</th><th>چربی</th></tr></thead><tbody>'
                           + "".join(rows[:-1]) + '</tbody><tfoot>' + rows[-1] + '</tfoot></table></div>')
            elif meal["notes"]:
                pass
            else:
                out.append('<p class="missing">غذایی برای این وعده ثبت نشده است.</p>')
            out.append('</article>')
        out.append('</section>')
    out.append('</div>')
    return "".join(out)


_FC_SVG = ('<svg viewBox="0 0 64 64" aria-hidden="true"><path d="M7 49C21 39 37 28 58 12c-5 18-15 28-29 33l-9 6z" '
           'fill="currentColor"/><path d="M13 57c12-8 25-16 43-26-4 12-14 20-26 22z" fill="currentColor" '
           'opacity=".72"/></svg>')


def brand_logo(coach: Coach | None, storage: LocalStorage) -> Media | None:
    if coach is None or not coach.logo_path or not storage.exists(coach.logo_path):
        return None
    try:
        found = _valid(storage.read(coach.logo_path))
    except (OSError, ValueError):
        return None
    return found if found and found.kind in ("jpg", "png") else None


def _contacts_html(coach: Coach) -> str:
    rows: list[str] = []
    if coach.contact_phone:
        digits = re.sub(r"[^0-9+]", "", coach.contact_phone)
        rows.append(f'<li><a href="tel:{escape(digits)}"><span>تلفن</span> '
                    f'<bdi dir="ltr">{escape(coach.contact_phone)}</bdi></a></li>')
    if coach.contact_telegram:
        user = escape(coach.contact_telegram)
        rows.append(f'<li><a href="https://t.me/{user}" rel="noopener noreferrer" target="_blank">'
                    f'<span>تلگرام</span> <bdi dir="ltr">@{user}</bdi></a></li>')
    if coach.contact_instagram:
        user = escape(coach.contact_instagram)
        rows.append(f'<li><a href="https://instagram.com/{user}" rel="noopener noreferrer" target="_blank">'
                    f'<span>اینستاگرام</span> <bdi dir="ltr">@{user}</bdi></a></li>')
    return f'<ul class="contacts">{"".join(rows)}</ul>' if rows else ""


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
    coach = await session.get(Coach, program.coach_id)
    brand = branding.BRAND_COLORS.get(getattr(coach, "brand_color", "") or "")
    body_style = f' style="--brand:{brand["main"]};--brand2:{brand["dark"]}"' if brand else ""
    if brand_logo(coach, storage) is not None:
        logo_html = (f'<img class="brand-logo" src="{token}/brand/logo" '
                     f'alt="لوگوی {escape(view.coach_name)}">')
    else:
        logo_html = f'<span class="fc-logo">{_FC_SVG}</span>'
    contacts = _contacts_html(coach) if coach is not None else ""
    meta = ([f"ورزشکار: {view.athlete_name}"] if view.athlete_name else [])
    if view.athlete_details:
        meta.append(f"مشخصات: {view.athlete_details}")
    meta.append(f"تاریخ: {ex_svc._fa(view.date)}")
    return (
        '<!doctype html>\n<html lang="fa" dir="rtl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src 'self'; "
        "media-src 'self'; font-src 'self'; style-src 'unsafe-inline'; base-uri 'none'\">"
        f"<title>{escape(view.title)}</title><style>{_font_faces()}{CSS}</style></head><body{body_style}>"
        '<header class="head"><div><div class="coach-top">' + logo_html
        + '<div class="brand-text"><div class="brand-name" dir="auto">'
        + f'{escape(view.coach_name)}</div><div class="brand-sub">برنامه‌ی تمرینی و غذایی</div></div>'
        + '<span class="brand-owner">FitCoach</span></div>'
        + f'<h1 dir="auto">{escape(view.title)}</h1><ul class="meta">'
        + "".join(f"<li>{escape(m)}</li>" for m in meta) + "</ul>" + contacts
        + '</div></header><main>'
        '<input class="tab-radio" type="radio" name="ptab" id="tab-workout" checked>'
        '<input class="tab-radio" type="radio" name="ptab" id="tab-nutrition">'
        '<div class="tabs" role="tablist"><label for="tab-workout">برنامه تمرینی</label>'
        '<label for="tab-nutrition">برنامه غذایی</label></div>'
        '<div class="panel-workout">'
        + (f'<p class="plan-note" dir="auto">{escape(view.notes)}</p>' if view.notes else "")
        + "".join(parts) + "</div>" + nutrition_html
        + f"</main><footer>{_FC_SVG}<span>ساخته‌شده با FitCoach</span></footer></body></html>")
