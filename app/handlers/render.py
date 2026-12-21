"""متن‌های مشترک نمایش برنامه (مربی و ورزشکار)."""
from __future__ import annotations

from app.database.models import Program, ProgramItem, ProgramStatus
from app.services.exercise_service import media_badges as es_badges
from app.services import program_service as ps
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
