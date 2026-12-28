"""Public read-only page for a single training cycle (/p/<token>).

Uses the same server-rendered Persian/RTL page architecture, brand layer and media
endpoints as regular plan pages. Visitors can browse phases/weeks without JavaScript,
open a week's workout plan and see its nutrition plan.
"""
from __future__ import annotations

from datetime import timedelta
from html import escape
from itertools import groupby

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import select

from app.database.models import Coach, CyclePhase, TrainingCycle
from app.services import branding, cycle_service, export_service as ex_svc, nutrition_service, plan_page
from app.services.storage import LocalStorage

CYCLE_CSS = """
body.cycle-page .panel-nutrition{display:block}
.cycle-overview{margin:0 0 18px}
.cycle-phase{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:12px;margin:0 0 10px}
.cycle-phase-head{display:flex;align-items:flex-start;gap:10px}
.cycle-phase-num{flex:none;min-width:32px;height:32px;border-radius:8px;background:var(--brand);color:#fff;
  text-align:center;line-height:32px;font-weight:700}
.cycle-phase h3{margin:0;display:block;font-size:1rem}
.cycle-phase p{margin:4px 0 0;color:var(--soft);font-size:.86rem;white-space:pre-wrap}
.week-links{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.week-link{display:inline-flex;align-items:center;gap:8px;text-decoration:none;background:var(--bg);
  border:1px solid var(--line);color:var(--ink);border-radius:10px;padding:6px 10px;font-size:.84rem;font-weight:600}
.week-link:hover,.week-link:focus-visible{border-color:var(--brand);outline:2px solid var(--brand);outline-offset:1px}
.week-link.active{background:var(--brand);border-color:var(--brand);color:#fff}
.week-link .dot{width:7px;height:7px;border-radius:50%;background:var(--accent);flex:none}
.week-link.active .dot{background:#fff}
.week-link .miss{opacity:.65;font-weight:400}
.cycle-week-title{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 6px}
.cycle-week-title h2{margin:0}
.cycle-week-title .badge{background:var(--brand);color:#fff}
.cycle-meta{color:var(--soft);font-size:.86rem;margin:0 0 10px}
.cycle-section{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px;margin:0 0 12px;
  box-shadow:0 1px 2px rgba(16,24,40,.06)}
.cycle-section>h2{margin:0 0 8px}
.cycle-section .meal article{border:0;box-shadow:none;padding:0;margin-bottom:12px}
.cycle-plan-name{font-weight:700;margin:0 0 8px;color:var(--brand)}
.cycle-nutrition .nutr-head h2{font-size:1.05rem}
@media (max-width:420px){.cycle-section{padding:12px}.week-link{font-size:.8rem;padding:5px 8px}}
"""


def _fa(value) -> str:
    return escape(ex_svc._fa(value))


def _date_text(value) -> str:
    return _fa(str(value)) if value else ""


def _week_dates(cycle: TrainingCycle, week) -> str:
    start = week.start_date
    if start is None and cycle.start_date is not None:
        start = cycle.start_date + timedelta(days=7 * max(0, (week.position or 1) - 1))
    if start is None:
        return ""
    end = start + timedelta(days=6)
    return f"{_date_text(start)} تا {_date_text(end)}"


async def render(session: AsyncSession, storage: LocalStorage, cycle: TrainingCycle, token: str,
                 query, bot: Bot | None = None) -> str:
    weeks_rows = await cycle_service.public_programs(session, cycle)
    phases = list((await session.execute(
        select(CyclePhase).where(CyclePhase.cycle_id == cycle.id)
        .order_by(CyclePhase.position, CyclePhase.id))).scalars())
    total = len(weeks_rows)
    try:
        selected = int(query.get("w", "1") or "1")
    except (TypeError, ValueError):
        selected = 1
    selected = 1 if total == 0 else min(max(1, selected), total)
    by_id = {w.id: (i + 1, w, workout, nutrition)
             for i, (w, workout, nutrition) in enumerate(weeks_rows)}
    phases_weeks = {p.id: [] for p in phases}
    loose = []
    for item in by_id.values():
        if item[1].phase_id in phases_weeks:
            phases_weeks[item[1].phase_id].append(item)
        else:
            loose.append(item)

    coach = await session.get(Coach, cycle.coach_id)
    brand = branding.BRAND_COLORS.get(getattr(coach, "brand_color", "") or "")
    body_style = f' style="--brand:{brand["main"]};--brand2:{brand["dark"]}"' if brand else ""
    if plan_page.brand_logo(coach, storage) is not None:
        logo_html = f'<img class="brand-logo" src="{token}/brand/logo" alt="لوگوی مربی">'
    else:
        logo_html = f'<span class="fc-logo">{plan_page._FC_SVG}</span>'
    coach_name = (getattr(coach, "display_name", None) or (coach.user.full_name if coach and coach.user else None)
                  or "مربی FitCoach")
    contacts = plan_page._contacts_html(coach) if coach is not None else ""
    meta = [f"طول چرخه: {_fa(total)} هفته"]
    if phases:
        meta.append(f"{_fa(len(phases))} فاز")
    if cycle.start_date:
        meta.append(f"شروع: {_date_text(cycle.start_date)}")

    # Overview: every phase and its weeks, plus weeks outside phases.
    overview = []
    for idx, ph in enumerate(phases, 1):
        links = []
        for n, w, workout, nutrition in phases_weeks.get(ph.id, []):
            state = ("تمرین" if workout else "") + (" + تغذیه" if nutrition else "")
            if not workout and not nutrition:
                state = "بدون برنامه"
            cls = "week-link active" if n == selected else "week-link"
            links.append(f'<a class="{cls}" href="?w={n}#week"><span class="dot"></span>'
                         f'<span>هفته {_fa(n)}{(" · " + escape(w.title)) if w.title else ""}</span>'
                         f'<span class="miss">{escape(state)}</span></a>')
        objective = f'<p dir="auto">{escape(ph.objective)}</p>' if ph.objective else ""
        overview.append(f'<div class="cycle-phase"><div class="cycle-phase-head">'
                        f'<span class="cycle-phase-num">{_fa(idx)}</span><div><h3 dir="auto">{escape(ph.title)}</h3>'
                        f'{objective}</div></div><div class="week-links">{"".join(links)}</div></div>')
    if loose:
        links = []
        for n, w, workout, nutrition in loose:
            state = ("تمرین" if workout else "") + (" + تغذیه" if nutrition else "")
            if not workout and not nutrition:
                state = "بدون برنامه"
            cls = "week-link active" if n == selected else "week-link"
            links.append(f'<a class="{cls}" href="?w={n}#week"><span class="dot"></span>'
                         f'<span>هفته {_fa(n)}{(" · " + escape(w.title)) if w.title else ""}</span>'
                         f'<span class="miss">{escape(state)}</span></a>')
        overview.append(f'<div class="cycle-phase"><div class="cycle-phase-head">'
                        f'<span class="cycle-phase-num">◇</span><div><h3>هفته‌های مستقل</h3></div></div>'
                        f'<div class="week-links">{"".join(links)}</div></div>')
    if not overview:
        overview.append('<p class="missing">هنوز فاز یا هفته‌ای در این چرخه ثبت نشده است.</p>')

    # Selected week detail.
    week_html = []
    if total:
        n, week, workout, nutrition = by_id[selected]
        phase_title = next((p.title for p in phases if p.id == week.phase_id), None)
        title = f'<span class="n">{_fa(n)}</span><span>هفته {_fa(n)}{(" · " + escape(week.title)) if week.title else ""}</span>'
        if phase_title:
            title += f'<span class="badge">{escape(phase_title)}</span>'
        week_html.append(f'<div id="week"><div class="cycle-week-title"><h2>{title}</h2></div>')
        date_text = _week_dates(cycle, week)
        if date_text:
            week_html.append(f'<p class="cycle-meta">بازه‌ی هفته: {date_text}</p>')
        if week.notes:
            week_html.append(f'<p class="plan-note" dir="auto">{escape(week.notes)}</p>')

        # Workout plan for this week. Media indices follow the fixed order of all attached workout plans.
        if workout is not None:
            offset = sum(len(p.items) for _, p, _ in weeks_rows[:selected - 1] if p is not None)
            view = await ex_svc.build_view(session, storage, workout)
            exercises = [i.source.exercise for i in view.items]
            kinds: dict[int, str | None] = {}
            blocks = []
            for idx, (item, ex) in enumerate(zip(view.items, exercises), 1):
                kind = None
                if ex:
                    if ex.id not in kinds:
                        kinds[ex.id] = await plan_page.media_kind(ex, storage, bot)
                    kind = kinds[ex.id]
                media_index = offset + idx
                block = (plan_page._demo(item.name, f"{token}/m/{media_index}", kind) if kind
                         else '<p class="missing">نمایش حرکت برای این تمرین در دسترس نیست.</p>')
                blocks.append((item, plan_page._exercise(item.number, item, ex, block)))
            parts = []
            for _, group in groupby(blocks, key=lambda c: c[0].group_id):
                rows = list(group)
                first = rows[0][0]
                note = f'<p class="plan-note" dir="auto">{escape(first.group_notes)}</p>' if first.group_notes else ""
                parts.append(f'<section><h2 dir="auto">{escape(first.group or "حرکات تمرین")}</h2>{note}'
                             + "".join(c for _, c in rows) + "</section>")
            if not parts:
                parts.append('<p class="missing">برای این برنامه هنوز حرکتی ثبت نشده است.</p>')
            week_html.append(f'<section class="cycle-section"><h2>برنامه‌ی تمرینی</h2>'
                             f'<p class="cycle-plan-name" dir="auto">{escape(workout.title)}</p>'
                             + "".join(parts) + "</section>")
        else:
            week_html.append('<section class="cycle-section"><h2>برنامه‌ی تمرینی</h2>'
                             '<p class="missing">برای این هفته برنامه‌ی تمرینی ثبت نشده است.</p></section>')

        if nutrition is not None:
            nplan = await nutrition_service.current(session, nutrition.id)
            nhtml = plan_page._nutrition_html(nplan)
            week_html.append(f'<section class="cycle-section cycle-nutrition"><h2>برنامه‌ی غذایی</h2>'
                             f'<p class="cycle-plan-name" dir="auto">{escape(nutrition.title)}</p>'
                             f'{nhtml}</section>')
        else:
            week_html.append('<section class="cycle-section"><h2>برنامه‌ی غذایی</h2>'
                             '<p class="missing">برای این هفته برنامه‌ی غذایی ثبت نشده است.</p></section>')
        week_html.append("</div>")
    else:
        week_html.append('<div id="week"><p class="missing">هنوز هفته‌ای ثبت نشده است.</p></div>')

    notes_html = f'<p class="plan-note" dir="auto">{escape(cycle.notes)}</p>' if cycle.notes else ""
    return (
        '<!doctype html>\n<html lang="fa" dir="rtl"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; img-src 'self'; "
        "media-src 'self'; font-src 'self'; style-src 'unsafe-inline'; base-uri 'none'\">"
        f"<title>{escape(cycle.title)}</title>"
        f"<style>{plan_page._font_faces()}{plan_page.CSS}{CYCLE_CSS}</style></head>"
        f'<body class="cycle-page"{body_style}>'
        '<header class="head"><div><div class="coach-top">' + logo_html
        + '<div class="brand-text"><div class="brand-name" dir="auto">' + escape(coach_name)
        + '</div><div class="brand-sub">چرخه‌ی تمرینی حرفه‌ای</div></div>'
        + '<span class="brand-owner">FitCoach</span></div>'
        + f'<h1 dir="auto">{escape(cycle.title)}</h1><ul class="meta">'
        + "".join(f"<li>{escape(m)}</li>" for m in meta) + "</ul>" + contacts
        + '</div></header><main>'
        + notes_html
        + '<section><h2>ساختار چرخه</h2><div class="cycle-overview">' + "".join(overview) + "</div></section>"
        + "".join(week_html)
        + f"</main><footer>{plan_page._FC_SVG}<span>ساخته‌شده با FitCoach</span></footer></body></html>"
    )
