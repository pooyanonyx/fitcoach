"""Public read-only page for a single training cycle (/p/<token>).

Uses the same server-rendered Persian/RTL page architecture, official FitCoach branding,
official logo/contact details and media endpoints as regular plan pages. Visitors can browse
phases and weeks without JavaScript; with JavaScript, switching weeks updates in place without
a reload or sudden scroll jump.
"""
from __future__ import annotations

from datetime import timedelta
from html import escape
from itertools import groupby

from aiogram import Bot
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.database.models import CyclePhase, TrainingCycle
from app.services import cycle_service, export_service as ex_svc, nutrition_service, plan_page
from app.services.storage import LocalStorage

CYCLE_CSS = """
/* cycle overview: phase timeline with week chips */
.cycle-summary{display:flex;flex-wrap:wrap;gap:8px;margin:16px 0 0}
.summary-chip{display:inline-flex;align-items:center;gap:6px;background:var(--card);border:1px solid var(--line);
  border-radius:12px;padding:7px 12px;font-size:.84rem;font-weight:700;box-shadow:var(--shadow)}
.summary-chip .ico{width:16px;height:16px;color:var(--brand)}
.summary-chip span{color:var(--soft);font-weight:500}
.cycle-block{margin-top:18px}
.cycle-block-title{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:0 0 12px}
.cycle-block-title h2{margin:0}
.cycle-block-title .hint{font-size:.8rem;color:var(--soft)}
.cycle-overview{position:relative;display:flex;flex-direction:column;gap:12px}
.cycle-timeline{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:12px;position:relative}
.cycle-timeline::before{content:"";position:absolute;top:22px;bottom:22px;right:19px;width:2px;
  background:linear-gradient(var(--brand),var(--brandSoft));border-radius:99px;z-index:0}
.timeline-item{display:flex;gap:12px;align-items:stretch;position:relative;z-index:1}
.phase-rail{flex:0 0 40px;display:flex;justify-content:center;padding-top:14px}
.phase-node{width:38px;height:38px;border-radius:12px;background:var(--brand);color:var(--brandInk);
  display:grid;place-items:center;font-weight:800;font-size:.95rem;box-shadow:0 4px 12px -6px var(--brand);
  border:3px solid var(--bg)}
.timeline-item.loose .phase-node{background:var(--card);color:var(--brand);border:2px dashed var(--brand)}
.phase-card{flex:1 1 0;min-width:0;background:var(--card);border:1px solid var(--line);border-radius:16px;
  padding:13px 14px;box-shadow:var(--shadow)}
.timeline-item.loose .phase-card{border-style:dashed;background:var(--card2)}
.phase-head{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:6px}
.phase-head h3{margin:0;font-size:1rem;line-height:1.6}
.phase-weeks-count{font-size:.76rem;font-weight:700;color:var(--brand);background:var(--brandSoft);
  border-radius:99px;padding:2px 9px;white-space:nowrap}
.phase-objective{margin:6px 0 0;color:var(--soft);font-size:.87rem;white-space:pre-wrap;overflow-wrap:anywhere}
.week-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(180px,1fr));gap:8px;margin-top:11px}
.week-link{display:flex;align-items:center;gap:9px;text-decoration:none;background:var(--card2);
  border:1px solid var(--line);color:var(--ink);border-radius:12px;padding:8px 9px;min-width:0;
  transition:border-color .15s,background .15s,transform .12s,box-shadow .15s}
.week-link:hover,.week-link:focus-visible{border-color:var(--brand);outline:2px solid var(--brand);outline-offset:1px}
.week-link:active{transform:scale(.985)}
.week-link.active{background:var(--brand);border-color:var(--brand);color:var(--brandInk);
  box-shadow:0 6px 16px -8px var(--brand)}
.wk-num{flex:0 0 30px;width:30px;height:30px;border-radius:9px;background:var(--card);color:var(--brand);
  display:grid;place-items:center;font-weight:800;font-size:.84rem;border:1px solid var(--line)}
.week-link.active .wk-num{background:rgba(255,255,255,.18);color:#fff;border-color:transparent}
.wk-main{flex:1 1 0;min-width:0;display:flex;flex-direction:column;line-height:1.45}
.wk-label{font-size:.7rem;opacity:.75}
.wk-title{font-size:.84rem;font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.wk-tags{display:flex;flex-direction:column;align-items:flex-end;gap:2px;font-size:.66rem;flex:none}
.wk-tag{display:inline-flex;align-items:center;gap:3px;border-radius:99px;padding:1px 6px;
  background:var(--brandSoft);color:var(--brand);font-weight:700;white-space:nowrap}
.wk-tag .ico{width:11px;height:11px}
.wk-tag.none{background:none;color:var(--soft);font-weight:500}
.week-link.active .wk-tag{background:rgba(255,255,255,.2);color:#fff}
.week-link.active .wk-tag.none{color:rgba(255,255,255,.78)}
/* selected week stage */
.week-stage{margin-top:22px;scroll-margin-top:12px}
.week-panel+.week-panel{margin-top:0}
.week-panel{animation:weekIn .22s var(--ease)}
@keyframes weekIn{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
.week-head{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:14px;margin-bottom:12px;
  box-shadow:var(--shadow)}
.week-kicker{display:flex;flex-wrap:wrap;align-items:center;gap:7px;margin-bottom:6px}
.week-pill{display:inline-flex;align-items:center;gap:5px;background:var(--brand);color:var(--brandInk);
  border-radius:99px;padding:3px 11px;font-size:.78rem;font-weight:800}
.week-head h2{margin:4px 0 0;font-size:1.18rem;line-height:1.55;display:block}
.week-head h2::before{display:none}
.week-dates{display:flex;align-items:center;gap:5px;color:var(--soft);font-size:.82rem;margin:6px 0 0}
.week-dates .ico{width:15px;height:15px}
.week-head .plan-note{margin:10px 0 0;box-shadow:none}
.week-step-nav{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 12px}
.week-step{display:inline-flex;align-items:center;gap:5px;text-decoration:none;background:var(--card);
  border:1px solid var(--line);border-radius:11px;padding:7px 11px;font-size:.82rem;font-weight:700;
  color:var(--ink);min-height:38px;transition:border-color .15s,background .15s}
.week-step:hover,.week-step:focus-visible{border-color:var(--brand);outline:2px solid var(--brand);outline-offset:1px}
.week-step .ico{width:15px;height:15px}
.week-step.disabled{opacity:.4;pointer-events:none;background:none;border-style:dashed}
.week-step-next{margin-inline-start:auto}
.week-count-indicator{font-size:.78rem;color:var(--soft);font-weight:600}
/* week content cards */
.week-card{background:var(--card);border:1px solid var(--line);border-radius:16px;margin-bottom:12px;
  overflow:hidden;box-shadow:var(--shadow)}
.wc-head{display:flex;align-items:center;gap:10px;padding:12px 14px;border-bottom:1px solid var(--line);
  background:linear-gradient(135deg,var(--brandSoft),transparent)}
.week-card.nutrition .wc-head{background:linear-gradient(135deg,var(--warnBg),transparent)}
.wc-ic{flex:0 0 38px;width:38px;height:38px;border-radius:11px;display:grid;place-items:center;
  background:var(--brand);color:var(--brandInk)}
.week-card.nutrition .wc-ic{background:var(--warn);color:#fff}
.wc-title{min-width:0;flex:1}
.wc-eyebrow{display:block;font-size:.72rem;font-weight:700;color:var(--soft);letter-spacing:.01em}
.wc-title h3{margin:0;font-size:.98rem;line-height:1.5;overflow-wrap:anywhere}
.wc-body{padding:14px}
.wc-body>section:first-child>h2:first-child{margin-top:0}
.wc-body>section+section{margin-top:16px}
.week-card .meal article{background:var(--card2);box-shadow:none}
.week-card .targets div{background:var(--card2);box-shadow:none}
.week-card .nutr-note{background:var(--card2);box-shadow:none}
.week-card .nutr-head h2{font-size:1.02rem}
.week-card .wc-body>.nutr-head:first-child{display:none}
.week-empty{display:flex;flex-direction:column;align-items:center;gap:4px;text-align:center;color:var(--soft);
  padding:18px 10px;font-size:.88rem}
.week-empty .ico{width:26px;height:26px;opacity:.5}
.week-empty strong{color:var(--ink);font-size:.92rem}
@media (max-width:520px){
  .week-grid{grid-template-columns:1fr}
  .phase-rail{flex-basis:34px}
  .phase-node{width:32px;height:32px;border-radius:10px;font-size:.86rem;border-width:2px}
  .cycle-timeline::before{right:16px}
  .timeline-item{gap:9px}
  .phase-card,.week-head{padding:12px}
  .wc-head{padding:11px 12px}
  .wc-body{padding:12px}
  .week-link{padding:8px}
}
@media (prefers-reduced-motion:reduce){.week-panel{animation:none}}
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


def _week_tags(workout, nutrition) -> str:
    if not workout and not nutrition:
        return '<span class="wk-tags"><span class="wk-tag none">بدون برنامه</span></span>'
    tags = []
    if workout:
        tags.append(f'<span class="wk-tag">{plan_page.icon("dumbbell")}تمرین</span>')
    if nutrition:
        tags.append(f'<span class="wk-tag">{plan_page.icon("food")}تغذیه</span>')
    return f'<span class="wk-tags">{"".join(tags)}</span>'


def _week_link(n: int, week, workout, nutrition, selected: bool) -> str:
    active = n == selected
    cls = "week-link active" if active else "week-link"
    title = escape(week.title) if week.title else "هفته‌ی بدون عنوان"
    aria = ' aria-current="true"' if active else ""
    return (f'<a class="{cls}" href="?w={n}" data-week-link="{n}"{aria}>'
            f'<span class="wk-num">{_fa(n)}</span>'
            f'<span class="wk-main"><span class="wk-label">هفته {_fa(n)}</span>'
            f'<span class="wk-title" dir="auto">{title}</span></span>'
            f'{_week_tags(workout, nutrition)}</a>')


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

    contacts = await plan_page.contacts_html(session)
    meta = [f"طول چرخه: {_fa(total)} هفته"]
    if phases:
        meta.append(f"{_fa(len(phases))} فاز")
    if cycle.start_date:
        meta.append(f"شروع: {_date_text(cycle.start_date)}")
    meta_html = "".join(f"<li>{escape(m)}</li>" for m in meta)

    # Overview: phase timeline with every phase and its weeks, plus weeks outside phases.
    overview = []
    if phases:
        items = []
        for idx, ph in enumerate(phases, 1):
            ph_weeks = phases_weeks.get(ph.id, [])
            links = "".join(_week_link(n, w, workout, nutrition, selected)
                            for n, w, workout, nutrition in ph_weeks)
            week_grid = (f'<div class="week-grid">{links}</div>' if links
                         else '<p class="phase-objective">هفته‌ای در این فاز ثبت نشده است.</p>')
            objective = f'<p class="phase-objective" dir="auto">{escape(ph.objective)}</p>' if ph.objective else ""
            items.append(
                '<li class="timeline-item">'
                f'<div class="phase-rail"><span class="phase-node">{_fa(idx)}</span></div>'
                '<div class="phase-card"><div class="phase-head">'
                f'<h3 dir="auto">{escape(ph.title)}</h3>'
                f'<span class="phase-weeks-count">{_fa(len(ph_weeks))} هفته</span></div>'
                f'{objective}{week_grid}</div></li>')
        overview.append(f'<ol class="cycle-timeline">{"".join(items)}</ol>')
    if loose:
        links = "".join(_week_link(n, w, workout, nutrition, selected) for n, w, workout, nutrition in loose)
        overview.append(
            '<div class="cycle-overview"><div class="timeline-item loose">'
            f'<div class="phase-rail"><span class="phase-node">{plan_page.icon("clock")}</span></div>'
            '<div class="phase-card"><div class="phase-head"><h3>هفته‌های مستقل</h3>'
            f'<span class="phase-weeks-count">{_fa(len(loose))} هفته</span></div>'
            f'<div class="week-grid">{links}</div></div></div></div>')
    if not overview:
        overview.append('<p class="missing">هنوز فاز یا هفته‌ای در این چرخه ثبت نشده است.</p>')

    # Every week is rendered as a panel. The selected one is visible; the public script
    # switches panels in place without reloading the page.
    panels = []
    offsets: list[int] = []
    running = 0
    for _, workout, _ in weeks_rows:
        offsets.append(running)
        if workout is not None:
            running += len(workout.items)

    if total:
        for n in range(1, total + 1):
            _, week, workout, nutrition = by_id[weeks_rows[n - 1][0].id]
            phase_title = next((p.title for p in phases if p.id == week.phase_id), None)
            heading = f'هفته {_fa(n)}{(" · " + escape(week.title)) if week.title else ""}'
            badge = f'<span class="badge">{escape(phase_title)}</span>' if phase_title else ""
            date_text = _week_dates(cycle, week)
            dates_html = (f'<p class="week-dates">{plan_page.icon("clock")}'
                          f'<span>بازه‌ی هفته: {date_text}</span></p>' if date_text else "")
            notes_html = (f'<p class="plan-note" dir="auto">{escape(week.notes)}</p>'
                          if week.notes else "")
            prev_html = (f'<a class="week-step" href="?w={n - 1}" data-week-link="{n - 1}">'
                         f'{plan_page.icon("chevron-right")}<span>هفته‌ی قبل</span></a>'
                         if n > 1 else
                         '<span class="week-step disabled" aria-hidden="true">'
                         f'{plan_page.icon("chevron-right")}<span>هفته‌ی قبل</span></span>')
            next_html = (f'<a class="week-step week-step-next" href="?w={n + 1}" data-week-link="{n + 1}">'
                         f'<span>هفته‌ی بعد</span>{plan_page.icon("chevron-left")}</a>'
                         if n < total else
                         '<span class="week-step week-step-next disabled" aria-hidden="true">'
                         f'<span>هفته‌ی بعد</span>{plan_page.icon("chevron-left")}</span>')
            parts = [f'<div class="week-panel" data-week-panel="{n}"'
                     + ('' if n == selected else ' hidden') + '>']
            parts.append(
                '<div class="week-head"><div class="week-kicker">'
                f'<span class="week-pill">هفته {_fa(n)} از {_fa(total)}</span>{badge}</div>'
                f'<h2 dir="auto">{heading}</h2>{dates_html}{notes_html}</div>')
            parts.append(
                '<nav class="week-step-nav" aria-label="جابه‌جایی بین هفته‌ها">'
                + prev_html
                + f'<span class="week-count-indicator">هفته {_fa(n)} / {_fa(total)}</span>'
                + next_html + '</nav>')

            # Workout card for this week.
            if workout is not None:
                view = await ex_svc.build_view(session, storage, workout)
                exercises = [i.source.exercise for i in view.items]
                kinds: dict[int, str | None] = {}
                blocks = []
                offset = offsets[n - 1]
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
                groups = []
                for _, group in groupby(blocks, key=lambda c: c[0].group_id):
                    rows = list(group)
                    first = rows[0][0]
                    gnote = (f'<p class="plan-note" dir="auto">{escape(first.group_notes)}</p>'
                             if first.group_notes else "")
                    groups.append(f'<section><h2 dir="auto">{escape(first.group or "حرکات تمرین")}</h2>'
                                  f'{gnote}' + "".join(c for _, c in rows) + "</section>")
                if not groups:
                    groups.append('<p class="missing">برای این برنامه هنوز حرکتی ثبت نشده است.</p>')
                parts.append(
                    '<section class="week-card workout">'
                    f'<div class="wc-head"><span class="wc-ic">{plan_page.icon("dumbbell")}</span>'
                    '<div class="wc-title"><span class="wc-eyebrow">برنامه‌ی تمرینی</span>'
                    f'<h3 dir="auto">{escape(workout.title)}</h3></div></div>'
                    f'<div class="wc-body">{"".join(groups)}</div></section>')
            else:
                parts.append(
                    '<section class="week-card workout">'
                    f'<div class="wc-head"><span class="wc-ic">{plan_page.icon("dumbbell")}</span>'
                    '<div class="wc-title"><span class="wc-eyebrow">برنامه‌ی تمرینی</span>'
                    '<h3>تمرین این هفته</h3></div></div>'
                    '<div class="wc-body"><div class="week-empty">'
                    f'{plan_page.icon("dumbbell")}<strong>برنامه‌ی تمرینی ثبت نشده است</strong>'
                    '<span>برای این هفته هنوز برنامه‌ی تمرینی اضافه نشده است.</span>'
                    '</div></div></section>')

            # Nutrition card for this week.
            if nutrition is not None:
                nplan = await nutrition_service.current(session, nutrition.id)
                nhtml = plan_page._nutrition_html(nplan, wrap=False, heading=False)
                parts.append(
                    '<section class="week-card nutrition">'
                    f'<div class="wc-head"><span class="wc-ic">{plan_page.icon("food")}</span>'
                    '<div class="wc-title"><span class="wc-eyebrow">برنامه‌ی غذایی</span>'
                    f'<h3 dir="auto">{escape(nutrition.title)}</h3></div></div>'
                    f'<div class="wc-body">{nhtml}</div></section>')
            else:
                parts.append(
                    '<section class="week-card nutrition">'
                    f'<div class="wc-head"><span class="wc-ic">{plan_page.icon("food")}</span>'
                    '<div class="wc-title"><span class="wc-eyebrow">برنامه‌ی غذایی</span>'
                    '<h3>تغذیه این هفته</h3></div></div>'
                    '<div class="wc-body"><div class="week-empty">'
                    f'{plan_page.icon("food")}<strong>برنامه‌ی غذایی ثبت نشده است</strong>'
                    '<span>برای این هفته هنوز برنامه‌ی غذایی اضافه نشده است.</span>'
                    '</div></div></section>')
            parts.append('</div>')
            panels.append("".join(parts))
        week_html = f'<div id="week" class="week-stage">{"".join(panels)}</div>'
    else:
        week_html = ('<div id="week" class="week-stage"><p class="missing">'
                     'هنوز هفته‌ای ثبت نشده است.</p></div>')

    notes_html = (f'<p class="plan-note" dir="auto">{escape(cycle.notes)}</p>'
                  if cycle.notes else "")
    summary_chips = (
        '<div class="cycle-summary">'
        f'<span class="summary-chip">{plan_page.icon("dumbbell")}{_fa(total)}<span>هفته</span></span>'
        + (f'<span class="summary-chip">{plan_page.icon("activity")}{_fa(len(phases))}<span>فاز</span></span>'
           if phases else "")
        + (f'<span class="summary-chip">{plan_page.icon("clock")}{_date_text(cycle.start_date)}'
           '<span>شروع</span></span>' if cycle.start_date else "")
        + '</div>')
    main = (
        notes_html
        + summary_chips
        + '<section class="cycle-block"><div class="cycle-block-title"><h2>ساختار چرخه</h2>'
        + f'<span class="hint">{_fa(total)} هفته · {_fa(len(phases))} فاز</span></div>'
        + '<div class="cycle-overview">' + "".join(overview) + '</div></section>'
        + week_html
    )
    header = plan_page.brand_header(token, subtitle="چرخه‌ی تمرینی حرفه‌ای",
                                    title=escape(cycle.title), meta_html=meta_html, contacts=contacts)
    return plan_page.page_shell(title=cycle.title, body_class="cycle-page", header=header,
                                main=main, script=True, extra_css=CYCLE_CSS)
