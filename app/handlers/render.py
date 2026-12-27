"""متن‌های مشترک نمایش برنامه (مربی و ورزشکار)."""
from __future__ import annotations

from app.database.models import NutritionPlan, Program, ProgramItem, ProgramStatus
from app.services.exercise_service import media_badges as es_badges
from app.services import nutrition_service, program_service as ps
from app.utils.text import esc, rest_text, set_rep_text

STATUS_LABEL = {ProgramStatus.DRAFT: "📝 پیش‌نویس", ProgramStatus.ACTIVE: "✅ فعال", ProgramStatus.ARCHIVED: "📦 بایگانی"}


def media_marks(it: ProgramItem) -> str:
    ex = it.exercise
    if ex is None:
        return ""
    badges = es_badges(ex)
    return f" {badges}" if badges else ""


def details_text(it: ProgramItem) -> str:
    """ست×تکرار | استراحت — فقط مقادیر موجود."""
    bits = [b for b in (set_rep_text(it.sets, it.reps), (f"استراحت {rest_text(it.rest_seconds)}" if it.rest_seconds else "")) if b]
    return " | ".join(bits)


def item_line(n: int, it: ProgramItem) -> str:
    d = details_text(it)
    line = f"{n}. <b>{esc(it.exercise_name)}</b>{media_marks(it)}"
    if d:
        line += f" — {esc(d)}"
    if it.notes:
        line += f"\n    <i>{esc(it.notes)}</i>"
    return line


def items_block(items: list[ProgramItem], start: int = 1) -> str:
    return "\n".join(item_line(i, it) for i, it in enumerate(items, start)) or "هنوز حرکتی انتخاب نشده است."


def program_text(p: Program, *, page: int | None = None, per: int = 8) -> str:
    head = f"<b>{esc(p.title)}</b> — {STATUS_LABEL[p.status]}"
    if p.notes:
        head += f"\n{esc(p.notes)}"
    count = f"{len(ps.sessions(p))} جلسه · " if p.days else ""
    head += f"\n<i>{count}{len(p.items)} حرکت</i>"
    # هر ردیف: (جلسه، شماره‌ی داخل جلسه، حرکت)
    rows = [(s, i, it) for s in ps.sessions(p) for i, it in enumerate(s[2], 1)]
    if page is not None:
        rows = rows[page * per:(page + 1) * per]
    lines, last = [], None
    for (n, day, _), i, it in rows:
        if day is not None and day.id != last:
            last = day.id
            lines.append(f"\n🔹 <b>{esc(ps.session_label(n, day))}</b>")
            if day.notes:
                lines.append(f"<i>{esc(day.notes[:300])}</i>")
        lines.append(item_line(i, it))
    body = "\n".join(lines).strip("\n") or "هنوز حرکتی انتخاب نشده است."
    return f"{head}\n\n{body}"


def chunks(text: str, limit: int = 3800) -> list[str]:
    """شکستن متن HTML روی مرز خط تا تگ‌ها نصفه نشوند (هر خط خودش کامل است)."""
    out, cur = [], ""
    for line in text.split("\n"):
        if cur and len(cur) + len(line) + 1 > limit:
            out.append(cur)
            cur = line
        else:
            cur = f"{cur}\n{line}" if cur else line
    if cur:
        out.append(cur)
    return out


_FA_DIGITS = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


def _num(value) -> str:
    if value is None or value == "":
        return "—"
    num = float(value)
    text = str(int(num)) if num.is_integer() else f"{num:.1f}"
    return text.translate(_FA_DIGITS)


def nutrition_text(n: NutritionPlan | None, *, title: str | None = None, limit: int = 3000) -> str:
    """خلاصه‌ی HTML برنامه‌ی غذایی برای ربات (مربی و ورزشکار)."""
    data = nutrition_service.as_dict(n)
    if not data or not nutrition_service.has_content(n):
        return "🥗 <b>برنامه‌ی غذایی</b>\nهنوز برنامه‌ی غذایی برای این برنامه ثبت نشده است.\n" \
               "ویرایش کامل تمرین و تغذیه در Mini App در دسترس است."
    head = f"🥗 <b>{esc(data['title'] or title or 'برنامه‌ی غذایی')}</b>"
    if data["goal_label"]:
        head += f" — <i>{esc(data['goal_label'])}</i>"
    lines = [head]
    targets = []
    if data["daily_calories"] is not None:
        targets.append(f"کالری {_num(data['daily_calories'])}")
    if data["protein_g"] is not None:
        targets.append(f"پروتئین {_num(data['protein_g'])} گرم")
    if data["carbs_g"] is not None:
        targets.append(f"کربوهیدرات {_num(data['carbs_g'])} گرم")
    if data["fat_g"] is not None:
        targets.append(f"چربی {_num(data['fat_g'])} گرم")
    if data["fiber_g"] is not None:
        targets.append(f"فیبر {_num(data['fiber_g'])} گرم")
    if data["water_ml"] is not None:
        targets.append(f"آب {_num(data['water_ml'])} میلی‌لیتر")
    if targets:
        lines.append("🎯 اهداف روزانه: " + " · ".join(targets))
    t = data["totals"]
    lines.append(f"📊 جمع اقلام: {_num(t['calories'])} کالری · پروتئین {_num(t['protein_g'])} · "
                 f"کربوهیدرات {_num(t['carbs_g'])} · چربی {_num(t['fat_g'])}")
    for key, label in (("guidelines", "📝 نکات"), ("allergies", "⚠️ حساسیت‌ها و محدودیت‌ها"),
                       ("supplements", "💊 مکمل‌ها")):
        if data[key]:
            lines.append(f"{label}: {esc(data[key])}")
    for idx, meal in enumerate(data["meals"], 1):
        mtitle = f"🍽 <b>{idx}. {esc(meal['title'])}</b>"
        if meal["time"]:
            mtitle += f" (ساعت {esc(meal['time'])})"
        lines.append(mtitle)
        if meal["notes"]:
            lines.append(f"   <i>{esc(meal['notes'])}</i>")
        for it in meal["items"]:
            bits = []
            if it["amount"]:
                bits.append(esc(it["amount"]))
            if it["calories"] is not None:
                bits.append(f"{_num(it['calories'])} کالری")
            if it["protein_g"] is not None:
                bits.append(f"پ {_num(it['protein_g'])}")
            if it["carbs_g"] is not None:
                bits.append(f"ک {_num(it['carbs_g'])}")
            if it["fat_g"] is not None:
                bits.append(f"چ {_num(it['fat_g'])}")
            line = f"   • {esc(it['food_name'])}" + (f" — {' · '.join(bits)}" if bits else "")
            if it["substitute"]:
                line += f" | جایگزین: {esc(it['substitute'])}"
            if it["notes"]:
                line += f" ({esc(it['notes'])})"
            lines.append(line)
        mt = meal["totals"]
        if meal["items"]:
            lines.append(f"   جمع وعده: {_num(mt['calories'])} کالری · پ {_num(mt['protein_g'])} · "
                         f"ک {_num(mt['carbs_g'])} · چ {_num(mt['fat_g'])}")
    text = "\n".join(lines)
    return text[:limit] + ("…" if len(text) > limit else "")
