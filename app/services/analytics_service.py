"""Coach analytics from real FitCoach tables.

All time buckets use Tehran local time (Jalali months). Queries aggregate in the database so
the dashboard does not load plan, visit or export rows into Python.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ExportQuota, NutritionPlan, PlanLinkVisit, Program
from app.utils.dates import TEHRAN, as_utc, gregorian_to_jalali, jalali_to_gregorian, utcnow

MONTHS = 6
JALALI_MONTHS = ("فروردین", "اردیبهشت", "خرداد", "تیر", "مرداد", "شهریور",
                 "مهر", "آبان", "آذر", "دی", "بهمن", "اسفند")


def _prev_month(jy: int, jm: int) -> tuple[int, int]:
    return (jy - 1, 12) if jm == 1 else (jy, jm - 1)


def _month_start_utc(jy: int, jm: int) -> datetime:
    gy, gm, gd = jalali_to_gregorian(jy, jm, 1)
    return datetime(gy, gm, gd, tzinfo=TEHRAN).astimezone(timezone.utc)


def month_buckets(now: datetime | None = None, count: int = MONTHS) -> list[dict]:
    """Oldest-to-newest Jalali month buckets with UTC start/end and Tehran date bounds."""
    local = (as_utc(now) if now is not None else utcnow()).astimezone(TEHRAN)
    jy, jm, _ = gregorian_to_jalali(local.year, local.month, local.day)
    out = []
    for offset in range(count - 1, -1, -1):
        y, m = jy, jm
        for _ in range(offset):
            y, m = _prev_month(y, m)
        ny, nm = (y + 1, 1) if m == 12 else (y, m + 1)
        start_utc, end_utc = _month_start_utc(y, m), _month_start_utc(ny, nm)
        out.append({
            "key": f"{y:04d}-{m:02d}",
            "label": f"{JALALI_MONTHS[m - 1]} {y}",
            "start": start_utc,
            "end": end_utc,
            "start_date": start_utc.astimezone(TEHRAN).date(),
            "end_date": end_utc.astimezone(TEHRAN).date(),
        })
    return out


def _monthly_sums(column, buckets: list[dict], value=None):
    exprs = []
    for b in buckets:
        expr = (value if value is not None else 1)
        exprs.append(func.coalesce(func.sum(case((and_(column >= b["start"], column < b["end"]), expr), else_=0)), 0))
    return exprs


def _monthly_day_sums(column, value_column, buckets: list[dict]):
    exprs = []
    for b in buckets:
        exprs.append(func.coalesce(func.sum(case((
            and_(column >= b["start_date"], column < b["end_date"]), value_column), else_=0)), 0))
    return exprs


def _compare(current: int, previous: int) -> dict:
    change = None if previous == 0 and current > 0 else (
        0 if previous == 0 else round((current - previous) * 100 / previous)
    )
    return {"current": int(current), "previous": int(previous), "change_pct": change}


async def record_plan_visit(session: AsyncSession, program: Program, now: datetime | None = None) -> None:
    """Increment today's visit count for a plan (one aggregated row per plan per Tehran day)."""
    now = as_utc(now) if now is not None else utcnow()
    day = now.astimezone(TEHRAN).date()
    res = await session.execute(
        update(PlanLinkVisit).where(PlanLinkVisit.program_id == program.id, PlanLinkVisit.day == day)
        .values(count=PlanLinkVisit.count + 1)
    )
    if res.rowcount:
        return
    try:
        async with session.begin_nested():
            session.add(PlanLinkVisit(coach_id=program.coach_id, program_id=program.id, day=day, count=1))
            await session.flush()
    except IntegrityError:
        await session.execute(
            update(PlanLinkVisit).where(PlanLinkVisit.program_id == program.id, PlanLinkVisit.day == day)
            .values(count=PlanLinkVisit.count + 1)
        )


async def coach_overview(session: AsyncSession, coach_id: int, now: datetime | None = None) -> dict:
    now = as_utc(now) if now is not None else utcnow()
    buckets = month_buckets(now)

    status_rows = (await session.execute(
        select(Program.status, func.count()).where(Program.coach_id == coach_id, Program.is_template.is_(False),
                                                     Program.cycle_id.is_(None))
        .group_by(Program.status)
    )).all()
    by_status = {(st.value if hasattr(st, "value") else str(st)): int(n) for st, n in status_rows}
    total_plans = sum(by_status.values())
    active = by_status.get("ACTIVE", 0)
    templates = int((await session.execute(
        select(func.count()).select_from(Program).where(Program.coach_id == coach_id, Program.is_template.is_(True))
    )).scalar_one())
    nutrition_plans = int((await session.execute(
        select(func.count()).select_from(Program).join(NutritionPlan, NutritionPlan.program_id == Program.id)
        .where(Program.coach_id == coach_id, Program.is_template.is_(False), Program.cycle_id.is_(None))
    )).scalar_one())
    public_links = int((await session.execute(
        select(func.count()).select_from(Program).where(
            Program.coach_id == coach_id, Program.is_template.is_(False), Program.cycle_id.is_(None),
            Program.share_token.is_not(None))
    )).scalar_one())
    exports_total = int((await session.execute(
        select(func.count()).select_from(ExportQuota).where(ExportQuota.coach_id == coach_id,
                                                          ExportQuota.status == "completed")
    )).scalar_one())
    visits_total = int((await session.execute(
        select(func.coalesce(func.sum(PlanLinkVisit.count), 0)).where(PlanLinkVisit.coach_id == coach_id)
    )).scalar_one() or 0)
    top_links = [{"id": pid, "title": title, "visits": int(n or 0)} for pid, title, n in (await session.execute(
        select(Program.id, Program.title, func.coalesce(func.sum(PlanLinkVisit.count), 0))
        .join(Program, Program.id == PlanLinkVisit.program_id)
        .where(PlanLinkVisit.coach_id == coach_id)
        .group_by(Program.id, Program.title)
        .order_by(func.coalesce(func.sum(PlanLinkVisit.count), 0).desc(), Program.id)
        .limit(5)
    )).all()]

    plan_sums = (await session.execute(select(*_monthly_sums(Program.created_at, buckets)).where(
        Program.coach_id == coach_id, Program.is_template.is_(False), Program.cycle_id.is_(None)
    ))).one()
    export_sums = (await session.execute(select(*_monthly_sums(ExportQuota.created_at, buckets)).where(
        ExportQuota.coach_id == coach_id, ExportQuota.status == "completed"
    ))).one()
    visit_sums = (await session.execute(select(*_monthly_day_sums(PlanLinkVisit.day, PlanLinkVisit.count, buckets)).where(
        PlanLinkVisit.coach_id == coach_id
    ))).one()

    monthly = []
    for i, b in enumerate(buckets):
        monthly.append({
            "key": b["key"],
            "label": b["label"],
            "plans": int(plan_sums[i] or 0),
            "visits": int(visit_sums[i] or 0),
            "exports": int(export_sums[i] or 0),
        })
    current, previous = monthly[-1], monthly[-2] if len(monthly) > 1 else {"plans": 0, "visits": 0, "exports": 0}
    return {
        "plans": {"total": total_plans, "active": active, "inactive": total_plans - active, "templates": templates},
        "features": {
            "nutrition_plans": nutrition_plans,
            "templates": templates,
            "public_links": public_links,
            "exports": exports_total,
        },
        "visits": {"total": visits_total, "top": top_links},
        "monthly": monthly,
        "comparison": {
            "plans": _compare(current["plans"], previous["plans"]),
            "visits": _compare(current["visits"], previous["visits"]),
            "exports": _compare(current["exports"], previous["exports"]),
        },
    }
