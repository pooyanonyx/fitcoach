"""خروجی PDF (ReportLab) و Excel (openpyxl) از یک برنامه‌ی تمرینی؛ فارسی/راست‌به‌چپ."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import io
import re
import html as _html
from dataclasses import dataclass, fields, replace
from itertools import groupby
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import CondPageBreak, Flowable
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Athlete, Coach, Program
from app.services import nutrition_service, program_service as ps, public_links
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
    group: str | None = None    # عنوان جلسه (فقط برنامه‌ی چندجلسه‌ای)
    group_id: int | None = None
    group_notes: str | None = None
    number: int = 0             # شماره‌ی حرکت داخل جلسه
    source: object = None       # ProgramItem اصلی (برای رسانه‌ها)
    gif_link: str | None = None  # لینک GIF: عمومی (وب یا دیپ‌لینک تلگرام)


def grouped(items: list[ItemView]) -> list[list[ItemView]]:
    """حرکات به تفکیک جلسه (برنامه‌ی تک‌جلسه‌ای: یک گروه)."""
    return [list(rows) for _, rows in groupby(items, key=lambda i: i.group_id)]


@dataclass
class ProgramView:
    title: str
    coach_name: str
    athlete_name: str | None
    date: str
    notes: str | None
    items: list[ItemView]
    athlete_details: str | None = None
    nutrition: dict | None = None   # برنامه‌ی غذایی متصل (خروجی nutrition_service.as_dict)


def _thumb(storage: LocalStorage, path: str | None) -> bytes | None:
    """تصویر کوچک از GIF واقعی (فریم اول) یا تصویر JPG/PNG (MP4 تصویر ثابت ندارد)."""
    if not path or not path.lower().endswith((".gif", ".jpg", ".jpeg", ".png")) or not storage.exists(path):
        return None
    try:
        from PIL import Image
        with Image.open(storage.resolve(path), formats=("GIF", "JPEG", "PNG")) as im:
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
    # لینک‌ها پیش از حلقه ساخته می‌شوند (فقط برای خروجی متنی که bot_username دارد)
    links: dict[int, str] = {}
    if bot_username:
        for ex in [it.exercise for it in program.items]:
            if public_links.shareable(ex) and ex.id not in links:
                links[ex.id] = await public_links.link_for(session, ex, bot_username)
    items = []
    ordered = [(n, day, i, it) for n, day, rows in ps.sessions(program) for i, it in enumerate(rows, 1)]
    for n, day, number, it in ordered:
        ex = it.exercise
        items.append(ItemView(
            it.exercise_name, it.sets, it.reps, it.rest_seconds, it.notes,
            url=ex.video_url if ex else None,
            thumb=(_thumb(storage, ex.gif_path) or _thumb(storage, ex.image_path)) if ex else None,
            has_gif=bool(ex and ex.has_gif),
            group=ps.session_label(n, day) if day else None,
            group_id=day.id if day else None,
            group_notes=day.notes if day else None,
            number=number,
            source=it,
            # فقط وقتی لینک واقعاً GIF را نشان می‌دهد: حرکت مرکزی، فعال و دارای GIF
            gif_link=links.get(ex.id) if ex else None,
        ))
    aname = ps.athlete_display(program, athlete) or None
    details = []
    if program.athlete_weight:
        details.append(f"وزن: {program.athlete_weight}")
    if program.athlete_height:
        details.append(f"قد: {program.athlete_height}")
    if program.athlete_notes:
        details.append(program.athlete_notes)
    nutrition = nutrition_service.as_dict(await nutrition_service.current(session, program.id))
    return ProgramView(program.title, cname, aname,
                       fmt_date(program.published_at or program.created_at), program.notes, items,
                       " · ".join(details) or None, nutrition)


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


# یک نخ: ساخت فایل ربات را متوقف نکند و reportlab هم‌زمان اجرا نشود.
_builder = ThreadPoolExecutor(max_workers=1, thread_name_prefix="export")


async def build_file(kind: str, v: ProgramView) -> bytes:
    build = {"pdf": build_pdf, "xlsx": build_xlsx}[kind]
    return await asyncio.get_running_loop().run_in_executor(_builder, build, v)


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
    if v.athlete_details:
        meta.append(v.athlete_details)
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

    for group in grouped(v.items):
        if group[0].group:
            story += [Spacer(1, 3 * mm), CondPageBreak(35 * mm), P(group[0].group, h2)]
            if group[0].group_notes:
                story.append(P(group[0].group_notes, body))
            story.append(Spacer(1, 1.5 * mm))
        rows = [[P(h, th, cw[i] - 4) for i, (_, h, _) in enumerate(spec)]]
        for it in group:
            cells = {
                "n": P(str(it.number), cell, cw[-1] - 6),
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

        # splitInRow: a very long note may be taller than a page
        t = Table(rows, colWidths=cw, repeatRows=1, splitInRow=1)
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), navy),
            ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#d5dbdf")),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#b0b7bd")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]
        style += [("BACKGROUND", (0, r), (-1, r), colors.HexColor("#f2f6f9")) for r in range(2, len(rows), 2)]
        t.setStyle(TableStyle(style))
        story.append(t)

    if v.nutrition:
        n = v.nutrition
        story += [Spacer(1, 5 * mm), CondPageBreak(35 * mm),
                  P(n.get("title") or "برنامه غذایی", h2)]
        tline = []
        for label, key, unit in (("کالری", "daily_calories", ""), ("پروتئین", "protein_g", " گرم"),
                                 ("کربوهیدرات", "carbs_g", " گرم"), ("چربی", "fat_g", " گرم"),
                                 ("فیبر", "fiber_g", " گرم"), ("آب", "water_ml", " میلی‌لیتر")):
            if n.get(key) is not None:
                tline.append(f"{label}: {n[key]}{unit}")
        if n.get("goal_label"):
            tline.insert(0, f"هدف: {n['goal_label']}")
        if tline:
            story.append(P(" · ".join(tline), body))
        for key, label in (("guidelines", "نکات"), ("allergies", "حساسیت‌ها و محدودیت‌ها"),
                           ("supplements", "مکمل‌ها")):
            if n.get(key):
                story.append(P(f"{label}: {n[key]}", body))
        meal_spec = [("name", "ماده غذایی", 0.30), ("amt", "مقدار", 0.15), ("cal", "کالری", 0.11),
                     ("p", "پروتئین", 0.11), ("c", "کربوهیدرات", 0.11), ("f", "چربی", 0.11),
                     ("sub", "جایگزین/توضیح", 0.11)][::-1]
        mw = [width * w for *_, w in meal_spec]
        for mi, meal in enumerate(n.get("meals") or [], 1):
            story += [Spacer(1, 2.5 * mm), P(f"{mi}. {meal['title']}" + (f" ({meal['time']})" if meal.get("time") else ""), h2)]
            if meal.get("notes"):
                story.append(P(meal["notes"], body))
            rows = [[P(h, th, mw[i] - 4) for i, (_, h, _) in enumerate(meal_spec)]]
            for it in meal.get("items") or []:
                cells = {
                    "name": P(it["food_name"], cell_r, 0.30 * width),
                    "amt": P(it.get("amount") or "", cell, 0.15 * width),
                    "cal": P("" if it.get("calories") is None else it["calories"], cell, 0.11 * width),
                    "p": P("" if it.get("protein_g") is None else it["protein_g"], cell, 0.11 * width),
                    "c": P("" if it.get("carbs_g") is None else it["carbs_g"], cell, 0.11 * width),
                    "f": P("" if it.get("fat_g") is None else it["fat_g"], cell, 0.11 * width),
                    "sub": P(" | ".join(x for x in (it.get("substitute"), it.get("notes")) if x), cell_r, 0.11 * width),
                }
                rows.append([cells[k] for k, _, _ in meal_spec])
            mt = meal.get("totals") or {}
            tot = {
                "name": P("جمع وعده", th, mw[-1] - 4), "amt": P("", cell, mw[-2] - 4),
                "cal": P(mt.get("calories", 0), cell, mw[-3] - 4),
                "p": P(mt.get("protein_g", 0), cell, mw[-4] - 4),
                "c": P(mt.get("carbs_g", 0), cell, mw[-5] - 4),
                "f": P(mt.get("fat_g", 0), cell, mw[-6] - 4),
                "sub": P("", cell, mw[-7] - 4),
            }
            rows.append([tot[k] for k, _, _ in meal_spec])
            t = Table(rows, colWidths=mw, repeatRows=1, splitInRow=1)
            style = [("BACKGROUND", (0, 0), (-1, 0), navy),
                     ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#d5dbdf")),
                     ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#b0b7bd")),
                     ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                     ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]
            style += [("BACKGROUND", (0, r), (-1, r), colors.HexColor("#f2f6f9")) for r in range(2, len(rows), 2)]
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
def _xlsx_text(value):
    return ILLEGAL_CHARACTERS_RE.sub("", value) if isinstance(value, str) else value


def _xlsx_safe(v: ProgramView) -> ProgramView:
    """Control characters pasted into a note would otherwise abort the whole export."""
    clean = lambda obj: replace(obj, **{f.name: _xlsx_text(getattr(obj, f.name)) for f in fields(obj)  # noqa: E731
                                        if f.name != "items"})
    return replace(clean(v), items=[clean(i) for i in v.items])


def build_xlsx(v: ProgramView) -> bytes:
    """یک برگه‌ی قابل‌ویرایش: اطلاعات برنامه + جدول حرکات. ستون آموزش: 👁 با لینک واقعی (نه آدرس خام)."""
    from openpyxl.drawing.image import Image as XLImage

    v = _xlsx_safe(v)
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
    if v.athlete_details:
        info.append(("مشخصات ورزشکار", v.athlete_details))
    if v.notes:
        info.append(("توضیحات", v.notes))
    for k, val in info:
        ws.append([k, val])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True)
        ws.cell(row=ws.max_row, column=2).alignment = right
    ws.append([])

    heads = ["#", "حرکت", "ست", "تکرار", "استراحت (ثانیه)", "توضیحات", "آموزش"]

    def header_row() -> int:
        ws.append(heads)
        for c in ws[ws.max_row][:len(heads)]:
            c.fill, c.font, c.alignment = head_fill, head_font, center
        return ws.max_row

    hrow = 0
    multi = any(i.group for i in v.items)
    if not multi:
        hrow = header_row()
    last_group = None
    for it in v.items:
        if it.group and it.group_id != last_group:   # هر جلسه: عنوان، راهنما و سرستون خودش
            last_group = it.group_id
            if ws.max_row and ws.cell(row=ws.max_row, column=1).value is not None:
                ws.append([None])
            ws.append([it.group])
            r = ws.max_row
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(heads))
            ws.cell(row=r, column=1).font = Font(bold=True, size=13, color="1B4F72")
            ws.cell(row=r, column=1).fill = PatternFill("solid", fgColor="E3EDF4")
            ws.cell(row=r, column=1).alignment = right
            if it.group_notes:
                ws.append([it.group_notes])
                r = ws.max_row
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(heads))
                ws.cell(row=r, column=1).alignment = right
                ws.row_dimensions[r].height = 18 * (1 + len(it.group_notes) // 90 + it.group_notes.count("\n"))
            header_row()
        # sets/reps/rest فقط در صورت وجود پر می‌شوند؛ خالی = سلول خالی (قابل ویرایش)
        ws.append([it.number, it.name, it.sets, it.reps, it.rest, it.notes or "", ""])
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
    if hrow:
        ws.freeze_panes = ws.cell(row=hrow + 1, column=1)
    # User text is data: a value starting with "=" must never be stored as a formula.
    for row in ws.iter_rows():
        for cell in row:
            if cell.data_type == "f":
                cell.data_type = "s"
    if v.nutrition:
        n = v.nutrition
        ws2 = wb.create_sheet("برنامه غذایی")
        ws2.sheet_view.rightToLeft = True
        ws2.append([n.get("title") or "برنامه غذایی"])
        ws2["A1"].font = Font(bold=True, size=16, color="1B4F72")
        for label, key, unit in (("هدف", "goal_label", ""), ("کالری هدف", "daily_calories", ""),
                                 ("پروتئین (گرم)", "protein_g", ""), ("کربوهیدرات (گرم)", "carbs_g", ""),
                                 ("چربی (گرم)", "fat_g", ""), ("فیبر (گرم)", "fiber_g", ""),
                                 ("آب (میلی‌لیتر)", "water_ml", "")):
            if n.get(key) not in (None, ""):
                ws2.append([label, n[key]])
                ws2.cell(row=ws2.max_row, column=1).font = Font(bold=True)
        for key, label in (("guidelines", "نکات"), ("allergies", "حساسیت‌ها و محدودیت‌ها"),
                           ("supplements", "مکمل‌ها")):
            if n.get(key):
                ws2.append([label, n[key]])
                ws2.cell(row=ws2.max_row, column=1).font = Font(bold=True)
                ws2.cell(row=ws2.max_row, column=2).alignment = right
        ws2.append([])
        for mi, meal in enumerate(n.get("meals") or [], 1):
            ws2.append([f"{mi}. {meal['title']}" + (f" ({meal['time']})" if meal.get("time") else "")])
            r = ws2.max_row
            ws2.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
            ws2.cell(row=r, column=1).font = Font(bold=True, size=13, color="1B4F72")
            ws2.cell(row=r, column=1).fill = PatternFill("solid", fgColor="E3EDF4")
            if meal.get("notes"):
                ws2.append([meal["notes"]])
                ws2.cell(row=ws2.max_row, column=1).alignment = right
            ws2.append(["ماده غذایی", "مقدار", "کالری", "پروتئین", "کربوهیدرات", "چربی", "جایگزین", "توضیح"])
            for c in ws2[ws2.max_row][:8]:
                c.fill, c.font, c.alignment = head_fill, head_font, center
            for it in meal.get("items") or []:
                ws2.append([it["food_name"], it.get("amount") or "", it.get("calories"), it.get("protein_g"),
                            it.get("carbs_g"), it.get("fat_g"), it.get("substitute") or "", it.get("notes") or ""])
                for col in (1, 2, 7, 8):
                    ws2.cell(row=ws2.max_row, column=col).alignment = right
            mt = meal.get("totals") or {}
            ws2.append(["جمع وعده", "", mt.get("calories", 0), mt.get("protein_g", 0),
                        mt.get("carbs_g", 0), mt.get("fat_g", 0), "", ""])
            for c in ws2[ws2.max_row][:8]:
                c.font = Font(bold=True)
            ws2.append([])
        for col, w in zip("ABCDEFGH", (34, 14, 10, 12, 14, 10, 24, 24)):
            ws2.column_dimensions[col].width = w
        for row in ws2.iter_rows():
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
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
    if v.athlete_details:
        lines.append((f"مشخصات: {v.athlete_details}", False))
    lines.append((f"📅 {_fa(v.date)}", False))
    return lines


def _nutrition_lines(n: dict) -> list[Line]:
    out: list[Line] = [("🥗 " + (n.get("title") or "برنامه غذایی"), True)]
    if n.get("goal_label"):
        out.append((f"هدف: {_fa(n['goal_label'])}", False))
    targets = []
    for label, key, unit in (("کالری", "daily_calories", ""), ("پروتئین", "protein_g", " گرم"),
                             ("کربوهیدرات", "carbs_g", " گرم"), ("چربی", "fat_g", " گرم"),
                             ("فیبر", "fiber_g", " گرم"), ("آب", "water_ml", " میلی‌لیتر")):
        if n.get(key) is not None:
            targets.append(f"{label}: {_fa(n[key])}{unit}")
    if targets:
        out.append((" | ".join(targets), False))
    for key, label in (("guidelines", "نکات"), ("allergies", "حساسیت‌ها و محدودیت‌ها"),
                       ("supplements", "مکمل‌ها")):
        if n.get(key):
            out += [(f"{label}: {x}", False) for x in str(n[key]).splitlines()]
    for mi, meal in enumerate(n.get("meals") or [], 1):
        head = f"{_fa(mi)}. {meal['title']}" + (f" (ساعت {_fa(meal['time'])})" if meal.get("time") else "")
        out.append((head, True))
        if meal.get("notes"):
            out += [(x, False) for x in str(meal["notes"]).splitlines()]
        for it in meal.get("items") or []:
            bits = []
            if it.get("amount"):
                bits.append(it["amount"])
            if it.get("calories") is not None:
                bits.append(f"{_fa(it['calories'])} کالری")
            if it.get("protein_g") is not None:
                bits.append(f"پ {_fa(it['protein_g'])}")
            if it.get("carbs_g") is not None:
                bits.append(f"ک {_fa(it['carbs_g'])}")
            if it.get("fat_g") is not None:
                bits.append(f"چ {_fa(it['fat_g'])}")
            line = f"• {it['food_name']}" + (f" — {' · '.join(bits)}" if bits else "")
            if it.get("substitute"):
                line += f" | جایگزین: {it['substitute']}"
            if it.get("notes"):
                line += f" ({it['notes']})"
            out.append((line, False))
        mt = meal.get("totals") or {}
        if meal.get("items"):
            out.append((f"جمع وعده: {_fa(mt.get('calories', 0))} کالری | پ {_fa(mt.get('protein_g', 0))} | "
                        f"ک {_fa(mt.get('carbs_g', 0))} | چ {_fa(mt.get('fat_g', 0))}", False))
    return out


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
    for it in v.items:
        lines = _item(it.number, it)
        if it.group and it.group_id != last_group:
            notes = [(x, False) for x in (it.group_notes or "").splitlines()]
            lines = [(f"▪️ {it.group}", True)] + notes + lines
            last_group = it.group_id
        blocks.append((lines, 1))
    if v.nutrition and nutrition_service.has_content_dict(v.nutrition):
        blocks.append((_nutrition_lines(v.nutrition), 1))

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
