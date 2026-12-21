"""خروجی PDF (ReportLab) و Excel (openpyxl) از یک برنامه‌ی تمرینی؛ فارسی/راست‌به‌چپ."""
from __future__ import annotations

import io
import re
import html as _html
from dataclasses import dataclass
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Athlete, Coach, Program
from app.services import public_links
from app.services.exercise_service import exercise_link
from app.services.storage import LocalStorage
from app.utils.dates import fmt_date, utcnow
from app.utils.text import rest_text, set_rep_text

FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_FONTS_READY = False
MESSAGE_LIMIT = 3800  # سقف پیام تلگرام ۴۰۹۶؛ حاشیه‌ی ایمن برای تگ‌های HTML


@dataclass
class ItemView:
    name: str
    sets: int | None
    reps: str | None
    rest: int | None
    notes: str | None
    url: str | None = None      # لینک ویدئو (در خروجی‌ها به‌صورت نشانگر 👁 کلیک‌پذیر)
    thumb: bytes | None = None  # فریم اول GIF
    has_gif: bool = False
    group: str | None = None    # عنوان روز (فقط برنامه‌های قدیمی)
    gif_link: str | None = None  # لینک GIF: عمومی، یا (اگر خاموش است) لینک داخل ربات


@dataclass
class ProgramView:
    title: str
    coach_name: str
    athlete_name: str | None
    date: str
    notes: str | None
    items: list[ItemView]


def _thumb(storage: LocalStorage, path: str | None) -> bytes | None:
    """تصویر کوچک از GIF واقعی (فریم اول) یا تصویر JPG/PNG (MP4 تصویر ثابت ندارد)."""
    if not path or not path.lower().endswith((".gif", ".jpg", ".jpeg", ".png")) or not storage.exists(path):
        return None
    try:
        from PIL import Image
        with Image.open(storage.resolve(path)) as im:
            im.seek(0)
            frame = im.convert("RGB")
            frame.thumbnail((160, 160))
            buf = io.BytesIO()
            frame.save(buf, "PNG")
            return buf.getvalue()
    except Exception:  # noqa: BLE001
        return None


async def build_view(session: AsyncSession, storage: LocalStorage, program: Program,
                     bot_username: str | None = None) -> ProgramView:
    coach = await session.get(Coach, program.coach_id)
    athlete = await session.get(Athlete, program.athlete_id) if program.athlete_id is not None else None
    cname = coach.display_name or coach.user.full_name or "مربی"
    day_titles = {d.id: d.title for d in program.days}  # فقط برنامه‌های قدیمی
    # لینک‌ها پیش از حلقه ساخته می‌شوند (فقط برای خروجی متنی که bot_username دارد)
    links: dict[int, str] = {}
    if bot_username:
        for ex in [it.exercise for it in program.items]:
            if public_links.shareable(ex) and ex.id not in links:
                links[ex.id] = (await public_links.link_for(session, ex) if public_links.enabled()
                                else exercise_link(bot_username, ex.id))
    items = []
    for it in sorted(program.items, key=lambda i: i.position):
        ex = it.exercise
        items.append(ItemView(
            it.exercise_name, it.sets, it.reps, it.rest_seconds, it.notes,
            url=ex.video_url if ex else None,
            thumb=(_thumb(storage, ex.gif_path) or _thumb(storage, ex.image_path)) if ex else None,
            has_gif=bool(ex and ex.has_gif),
            group=day_titles.get(it.day_id),
            # فقط وقتی لینک واقعاً GIF را نشان می‌دهد: حرکت مرکزی، فعال و دارای GIF
            gif_link=links.get(ex.id) if ex else None,
        ))
    return ProgramView(program.title, cname, (athlete.user.full_name or "ورزشکار") if athlete else None,
                       fmt_date(program.published_at or program.created_at), program.notes, items)


# ---------------- PDF ----------------

def _fonts() -> None:
    global _FONTS_READY
    if _FONTS_READY:
        return
    pdfmetrics.registerFont(TTFont("Vazir", str(FONT_DIR / "Vazirmatn-Regular.ttf")))
    pdfmetrics.registerFont(TTFont("Vazir-Bold", str(FONT_DIR / "Vazirmatn-Bold.ttf")))
    _FONTS_READY = True


_reshaper = arabic_reshaper.ArabicReshaper(configuration={"delete_harakat": True})


def _shape(text: str) -> str:
    return _reshaper.reshape(text)


def _rtl(text: str, font: str, size: float, max_w: float) -> str:
    """متن راست‌به‌چپ را دستی به خط‌ها می‌شکند و برای ReportLab آماده می‌کند."""
    out: list[str] = []
    for para in str(text).splitlines() or [""]:
        line: list[str] = []
        for w in para.split():
            trial = " ".join(line + [w])
            if line and pdfmetrics.stringWidth(_shape(trial), font, size) > max_w:
                out.append(" ".join(line))
                line = [w]
            else:
                line.append(w)
        out.append(" ".join(line))
    esc = lambda s: s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")  # noqa: E731
    return "<br/>".join(esc(get_display(_shape(l))) for l in out)


class EyeLink(Flowable):
    """نشانگر چشم 👁 + «مشاهده ویدئو» با لینک واقعی (کل ناحیه کلیک‌پذیر است). متن به‌صورت متن واقعی رسم می‌شود."""

    LABEL = "مشاهده ویدئو"

    def __init__(self, url: str, width: float) -> None:
        super().__init__()
        self.url, self.width, self.height = url, width, 7 * mm

    def wrap(self, _aw, _ah):
        return self.width, self.height

    def draw(self):
        c, w, h = self.canv, self.width, self.height
        blue = colors.HexColor("#0563C1")
        c.saveState()
        c.setStrokeColor(blue)
        c.setFillColor(blue)
        c.setLineWidth(0.8)
        cy = h / 2
        c.ellipse(w - 9 * mm, cy - 2.3 * mm, w - 1 * mm, cy + 2.3 * mm, stroke=1, fill=0)
        c.circle(w - 5 * mm, cy, 1.1 * mm, stroke=0, fill=1)
        c.setFont("Vazir", 8)
        c.drawRightString(w - 10.5 * mm, cy - 1.2 * mm, get_display(_shape(self.LABEL)))
        c.restoreState()
        c.linkURL(self.url, (0, 0, w, h), relative=1, thickness=0)


def build_pdf(v: ProgramView) -> bytes:
    _fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=14 * mm, rightMargin=14 * mm,
                            topMargin=14 * mm, bottomMargin=14 * mm, title=v.title)
    width = A4[0] - 28 * mm
    navy = colors.HexColor("#1b4f72")
    S = lambda name, size, font="Vazir", al=TA_RIGHT, color=colors.black: ParagraphStyle(  # noqa: E731
        name, fontName=font, fontSize=size, leading=size * 1.7, alignment=al, textColor=color)
    h1, h2, body, cell = S("h1", 18, "Vazir-Bold", color=navy), S("h2", 11.5, "Vazir-Bold", color=navy), S("b", 10), S("c", 9, al=TA_CENTER)
    cell_r = S("cr", 9)
    th = S("th", 9, "Vazir-Bold", TA_CENTER, colors.white)

    def P(text, style, w=width):
        return Paragraph(_rtl(text, style.fontName, style.fontSize, w), style)

    story = [P(v.title, h1)]
    meta = [f"مربی: {v.coach_name}"] + ([f"ورزشکار: {v.athlete_name}"] if v.athlete_name else []) + [f"تاریخ: {v.date}"]
    story.append(P("   |   ".join(meta), S("m", 9, color=colors.HexColor("#566573"))))
    if v.notes:
        story += [Spacer(1, 2 * mm), P(v.notes, body)]
    story.append(Spacer(1, 5 * mm))

    # ستون‌های خالی در کل برنامه حذف می‌شوند (بدون جایگزین ساختگی). ترتیب منطقی راست‌به‌چپ.
    any_sr = any(set_rep_text(i.sets, i.reps) for i in v.items)
    any_rest = any(i.rest for i in v.items)
    any_notes = any(i.notes for i in v.items)
    any_demo = any(i.url or i.thumb for i in v.items)
    spec = [("n", "#", 0.06), ("name", "حرکت", 0.30)]
    if any_sr:
        spec.append(("sr", "ست × تکرار", 0.14))
    if any_rest:
        spec.append(("rest", "استراحت", 0.12))
    if any_notes:
        spec.append(("notes", "توضیحات", 0.28))
    if any_demo:
        spec.append(("demo", "آموزش", 0.22))
    total = sum(w for *_, w in spec)
    spec = [(k, h, w / total) for k, h, w in spec][::-1]  # رسم از چپ؛ پس معکوس
    cw = [width * w for *_, w in spec]

    rows, group_rows, last_group = [[P(h, th, cw[i] - 4) for i, (_, h, _) in enumerate(spec)]], [], None
    for n, it in enumerate(v.items, 1):
        if it.group and it.group != last_group:
            rows.append([P(it.group, S("g", 9.5, "Vazir-Bold", color=navy), width - 6)] + [""] * (len(spec) - 1))
            group_rows.append(len(rows) - 1)
            last_group = it.group
        cells = {
            "n": P(str(n), cell, cw[-1] - 6),
            "name": P(it.name, cell_r, 0.3 * width),
            "sr": P(set_rep_text(it.sets, it.reps), cell, 0.14 * width),
            "rest": P(rest_text(it.rest), cell, 0.12 * width),
            "notes": P(it.notes or "", cell_r, 0.28 * width),
        }
        demo: list = []
        if it.thumb:
            demo.append(RLImage(io.BytesIO(it.thumb), width=20 * mm, height=20 * mm, kind="proportional"))
        if it.url:
            demo.append(EyeLink(it.url, 0.22 * width - 6))
        cells["demo"] = demo or ""
        rows.append([cells[k] for k, _, _ in spec])

    t = Table(rows, colWidths=cw, repeatRows=1)
    style = [
        ("BACKGROUND", (0, 0), (-1, 0), navy),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#d5dbdf")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#b0b7bd")),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]
    zebra = [r for r in range(1, len(rows)) if r not in group_rows]
    for k, r in enumerate(zebra):
        if k % 2:
            style.append(("BACKGROUND", (0, r), (-1, r), colors.HexColor("#f2f6f9")))
    for r in group_rows:
        style += [("SPAN", (0, r), (-1, r)), ("BACKGROUND", (0, r), (-1, r), colors.HexColor("#e3edf4"))]
    t.setStyle(TableStyle(style))
    story.append(t)

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Vazir", 8)
        canvas.setFillColor(colors.grey)
        canvas.drawCentredString(A4[0] / 2, 8 * mm, f"FitCoach  |  {_doc.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buf.getvalue()


# ---------------- Excel ----------------
def build_xlsx(v: ProgramView) -> bytes:
    """یک برگه‌ی قابل‌ویرایش: اطلاعات برنامه + جدول حرکات. ستون آموزش: 👁 با لینک واقعی (نه آدرس خام)."""
    from openpyxl.drawing.image import Image as XLImage

    wb = Workbook()
    ws = wb.active
    ws.title = "برنامه"
    ws.sheet_view.rightToLeft = True
    head_fill = PatternFill("solid", fgColor="1B4F72")
    head_font = Font(bold=True, color="FFFFFF")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True)

    ws.append([v.title])
    ws["A1"].font = Font(bold=True, size=16, color="1B4F72")
    info = [("مربی", v.coach_name)] + ([("ورزشکار", v.athlete_name)] if v.athlete_name else []) + [("تاریخ", v.date)]
    if v.notes:
        info.append(("توضیحات", v.notes))
    for k, val in info:
        ws.append([k, val])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        ws.cell(row=ws.max_row, column=2).alignment = right
    ws.append([])

    heads = ["#", "حرکت", "ست", "تکرار", "استراحت (ثانیه)", "توضیحات", "آموزش"]
    ws.append(heads)
    hrow = ws.max_row
    for c in ws[hrow]:
        c.fill, c.font, c.alignment = head_fill, head_font, center
    last_group, n = None, 0
    for it in v.items:
        if it.group and it.group != last_group:
            ws.append([it.group])
            ws.cell(row=ws.max_row, column=1).font = Font(bold=True, color="1B4F72")
            last_group = it.group
        n += 1
        # sets/reps/rest فقط در صورت وجود پر می‌شوند؛ خالی = سلول خالی (قابل ویرایش)
        ws.append([n, it.name, it.sets, it.reps, it.rest, it.notes or "", ""])
        r = ws.max_row
        for col in (1, 3, 4, 5):
            ws.cell(row=r, column=col).alignment = center
        ws.cell(row=r, column=2).alignment = right
        ws.cell(row=r, column=6).alignment = right
        demo = ws.cell(row=r, column=7)
        demo.alignment = center
        if it.url:
            demo.value = "👁 مشاهده ویدئو"
            demo.hyperlink = it.url
            demo.font = Font(color="0563C1", underline="single")
        if it.thumb:
            img = XLImage(io.BytesIO(it.thumb))
            img.width = img.height = 64
            ws.add_image(img, f"H{r}")
            ws.row_dimensions[r].height = 50
    for col, w in zip("ABCDEFGH", (5, 30, 8, 12, 16, 40, 20, 12)):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = ws.cell(row=hrow + 1, column=1)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ---------------- TXT: پیام(های) تلگرام ----------------
MAX_ITEMS_PER_MESSAGE = 30   # تلگرام حداکثر ۱۰۰ قالب/لینک در هر پیام را اعمال می‌کند
_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")

Line = tuple[str, bool]      # (متن خام، پررنگ)


def _fa(value) -> str:
    return str(value).translate(_FA_DIGITS)


def _size(text: str) -> int:
    """طول به واحد UTF-16 (همان معیار تلگرام)."""
    return len(text.encode("utf-16-le")) // 2


def _render(line: Line) -> str:
    text, bold = line
    escaped = _html.escape(text, quote=False)
    return f"<b>{escaped}</b>" if bold and text else escaped


def _split_line(line: Line, limit: int) -> list[Line]:
    """خطِ بسیار بلند را پیش از escape می‌شکند تا هیچ تگ یا &amp; نصفه نشود."""
    text, bold = line
    out: list[Line] = []
    while _size(_render((text, bold))) > limit:
        lo, hi = 1, min(len(text), limit)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if _size(_render((text[:mid], bold))) <= limit else (lo, mid - 1)
        cut = max(text.rfind(" ", 0, lo), text.rfind("\n", 0, lo))
        cut = cut if cut > lo // 2 else lo
        out.append((text[:cut].rstrip(), bold))
        text = text[cut:].lstrip()
    out.append((text, bold))
    return out


def _header(v: ProgramView) -> list[Line]:
    lines: list[Line] = [(f"📋 {v.title}", True)]
    if v.notes:
        lines += [(x, False) for x in v.notes.splitlines()]
    lines.append((f"👤 مربی: {v.coach_name}", False))
    if v.athlete_name:
        lines.append((f"ورزشکار: {v.athlete_name}", False))
    lines.append((f"📅 {_fa(v.date)}", False))
    return lines


def _item(n: int, it: ItemView) -> list[Line]:
    lines: list[Line] = [(f"{_fa(n)}. {it.name}", True)]
    sr = []
    if it.sets:
        sr.append(f"ست: {_fa(it.sets)}")
    if it.reps:
        sr.append(f"تکرار: {_fa(it.reps)}")
    if sr:
        lines.append((" | ".join(sr), False))
    if it.rest:
        lines.append((f"استراحت: {_fa(it.rest)} ثانیه", False))
    if it.notes:
        first, *more = it.notes.splitlines() or [""]
        lines += [(f"توضیحات: {first}", False)] + [(x, False) for x in more]
    if it.gif_link:
        lines.append((f"مشاهده GIF: {it.gif_link}", False))
    else:
        lines.append(("مشاهده GIF: در دسترس نیست", False))
    if it.url:
        lines.append((f"مشاهده ویدئو: {it.url}", False))
    return lines


def build_messages(v: ProgramView, limit: int = MESSAGE_LIMIT) -> list[str]:
    """پیام(های) HTML. هر حرکت تا حد امکان کامل در یک پیام می‌ماند؛ هر خط تگ‌های خودش را می‌بندد."""
    blocks, last_group = [(_header(v), 0)], None
    for n, it in enumerate(v.items, 1):
        lines = _item(n, it)
        if it.group and it.group != last_group:
            lines = [(f"▪️ {it.group}", True)] + lines
            last_group = it.group
        blocks.append((lines, 1))

    messages: list[str] = []
    current, items = "", 0
    for lines, count in blocks:
        parts = [_render(p) for line in lines for p in _split_line(line, limit)]
        block = "\n".join(parts)
        joined = f"{current}\n\n{block}" if current else block
        if current and (_size(joined) > limit or items + count > MAX_ITEMS_PER_MESSAGE):
            messages.append(current)
            current, items, joined = "", 0, block
        if _size(joined) <= limit:
            current, items = joined, items + count
            continue
        for part in parts:          # حرکتی که خودش از یک پیام بزرگ‌تر است
            joined = f"{current}\n{part}" if current else part
            if _size(joined) > limit:
                messages.append(current)
                joined = part
            current = joined
        items = count
    if current:
        messages.append(current)
    return messages


def safe_filename(title: str, ext: str) -> str:
    base = re.sub(r"[^\w\u0600-\u06FF .-]", "", title, flags=re.UNICODE).strip().replace(" ", "_")[:40] or "program"
    return f"{base}_{utcnow():%Y%m%d}.{ext}"
