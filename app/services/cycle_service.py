"""Professional training cycles (periodization) built from existing programs and nutrition plans.

Cycles are separate from regular plans. A week can point to a regular plan (reuse by reference,
no copy and no change to the original) or own an independent copy stored as a hidden Program
with ``cycle_id``. Cycle-owned copies cost no extra credit; creating, editing or copying a whole
cycle uses the configurable credit costs exactly once.
"""
from __future__ import annotations

import json
import secrets
from datetime import date

from sqlalchemy import case, delete, func, or_, select, update as sql_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Coach, CreditEntry, CyclePhase, CycleWeek, NutritionPlan, Program, ProgramStatus, TrainingCycle,
)
from app.services import credit_service, nutrition_service, plan_links, program_service as ps, settings_service as cfg
from app.utils.dates import utcnow

MAX_PHASES = 12
MAX_WEEKS = 80
MAX_TITLE = 120
MAX_PHASE_OBJECTIVE = 1000
MAX_WEEK_NOTES = 1000
MAX_CYCLE_NOTES = 2000
_BASE_KEYS = ("cost_cycle_create", "cost_cycle_edit", "cost_cycle_copy")


class CycleError(ps.ProgramError):
    pass


def _title(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _note(value, limit: int) -> str | None:
    text = str(value or "").strip()[:limit]
    return text or None


def _date(value, field: str) -> date | None:
    if value in (None, ""):
        return None
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        raise CycleError(f"تاریخ {field} نامعتبر است.") from None


def _slot_raw(value, field: str) -> dict | None:
    if value in (None, "", {}):
        return None
    if not isinstance(value, dict):
        raise CycleError(f"ساختار {field} نامعتبر است.")
    source = value.get("source") or ("ref" if value.get("ref") or value.get("plan_id") and not value.get("sessions") and not value.get("nutrition") else "owned")
    if source == "ref":
        try:
            plan_id = int(value.get("plan_id") or 0)
        except (TypeError, ValueError):
            plan_id = 0
        if plan_id <= 0:
            raise CycleError(f"برنامه‌ی {field} انتخاب نشده است.")
        return {"source": "ref", "plan_id": plan_id}
    if source != "owned":
        raise CycleError(f"نوع {field} نامعتبر است.")
    program_id = None
    if value.get("program_id") not in (None, ""):
        try:
            program_id = int(value.get("program_id"))
        except (TypeError, ValueError):
            raise CycleError(f"شناسه‌ی {field} نامعتبر است.") from None
    sessions = value.get("sessions") if "sessions" in value else value.get("sessionsData")
    return {
        "source": "owned",
        "program_id": program_id,
        "title": _title(value.get("title"), MAX_TITLE),
        "notes": _note(value.get("notes"), ps.NOTES_MAX),
        "sessions": sessions if isinstance(sessions, list) else [],
        "nutrition": value.get("nutrition"),
    }


def parse_structure(body: dict) -> dict:
    if not isinstance(body, dict):
        raise CycleError("ساختار درخواست نامعتبر است.")
    title = _title(body.get("title"), MAX_TITLE)
    if len(title) < 2:
        raise CycleError("نام چرخه خیلی کوتاه است.")
    phases_raw = body.get("phases") or []
    weeks_raw = body.get("weeks") or []
    if not isinstance(phases_raw, list) or not isinstance(weeks_raw, list):
        raise CycleError("ساختار فازها یا هفته‌ها نامعتبر است.")
    if len(phases_raw) > MAX_PHASES:
        raise CycleError(f"حداکثر {MAX_PHASES} فاز در هر چرخه مجاز است.")
    if len(weeks_raw) > MAX_WEEKS:
        raise CycleError(f"حداکثر {MAX_WEEKS} هفته در هر چرخه مجاز است.")
    phases, phase_keys = [], set()
    for idx, raw in enumerate(phases_raw):
        if not isinstance(raw, dict):
            raise CycleError("ساختار فاز نامعتبر است.")
        key = str(raw.get("key") if raw.get("key") is not None else f"p{idx}")[:32]
        if not key or key in phase_keys:
            raise CycleError("کلید فاز تکراری یا نامعتبر است.")
        phase_keys.add(key)
        name = _title(raw.get("title"), MAX_TITLE)
        if len(name) < 1:
            raise CycleError("نام هر فاز را وارد کنید.")
        phases.append({"key": key, "title": name,
                       "objective": _note(raw.get("objective"), MAX_PHASE_OBJECTIVE)})
    weeks = []
    for raw in weeks_raw:
        if not isinstance(raw, dict):
            raise CycleError("ساختار هفته نامعتبر است.")
        phase_key = raw.get("phase_key")
        phase_key = str(phase_key)[:32] if phase_key not in (None, "") else None
        if phase_key is not None and phase_key not in phase_keys:
            raise CycleError("فاز هفته پیدا نشد.")
        weeks.append({
            "phase_key": phase_key,
            "title": _title(raw.get("title"), 80),
            "notes": _note(raw.get("notes"), MAX_WEEK_NOTES),
            "start_date": _date(raw.get("start_date"), "شروع هفته"),
            "workout": _slot_raw(raw.get("workout"), "برنامه‌ی تمرینی"),
            "nutrition": _slot_raw(raw.get("nutrition"), "برنامه‌ی غذایی"),
        })
    return {"title": title, "notes": _note(body.get("notes"), MAX_CYCLE_NOTES),
            "start_date": _date(body.get("start_date"), "شروع چرخه"), "phases": phases, "weeks": weeks}


def _sessions_editor(p: Program) -> list[dict]:
    return [{
        "title": d.title if d else "", "notes": (d.notes if d else "") or "",
        "items": [{"exercise_id": it.exercise_id, "name": it.exercise_name, "sets": it.sets or "",
                   "reps": it.reps or "", "rest": it.rest_seconds if it.rest_seconds is not None else "",
                   "notes": it.notes or ""} for it in items],
    } for _, d, items in ps.sessions(p, with_empty=True)]


def _owned_canonical(p: Program, n: NutritionPlan | None) -> dict:
    return {
        "title": p.title, "notes": p.notes or "",
        "sessions": [{"title": d.title if d else "", "notes": (d.notes if d else "") or "",
                      "items": [[it.exercise_id, it.sets, it.reps, it.rest_seconds, it.notes or ""]
                                for it in items]}
                     for _, d, items in ps.sessions(p, with_empty=True)],
        "nutrition": nutrition_service.editable(n),
    }


async def _slot_canonical(session: AsyncSession, program_id: int | None):
    if not program_id:
        return None
    p = await session.get(Program, program_id, populate_existing=True)
    if p is None:
        return None
    if p.cycle_id is None:
        return {"ref": p.id}
    n = await nutrition_service.current(session, p.id)
    return {"owned": _owned_canonical(p, n)}


async def fingerprint(session: AsyncSession, cycle: TrainingCycle) -> str:
    """Stable structure/content fingerprint; row ids are ignored so retries and no-op saves are free."""
    phases = list((await session.execute(
        select(CyclePhase).where(CyclePhase.cycle_id == cycle.id)
        .order_by(CyclePhase.position, CyclePhase.id))).scalars())
    phase_index = {p.id: i for i, p in enumerate(phases)}
    weeks = list((await session.execute(
        select(CycleWeek).where(CycleWeek.cycle_id == cycle.id)
        .order_by(CycleWeek.position, CycleWeek.id))).scalars())
    rows = []
    for w in weeks:
        rows.append({
            "phase": phase_index.get(w.phase_id) if w.phase_id else None,
            "title": w.title or "", "notes": w.notes or "",
            "start_date": w.start_date.isoformat() if w.start_date else None,
            "workout": await _slot_canonical(session, w.program_id),
            "nutrition": await _slot_canonical(session, w.nutrition_program_id),
        })
    data = {"title": cycle.title, "notes": cycle.notes or "",
            "start_date": cycle.start_date.isoformat() if cycle.start_date else None,
            "phases": [{"title": p.title, "objective": p.objective or ""} for p in phases],
            "weeks": rows}
    return json.dumps(data, sort_keys=True, ensure_ascii=False)


async def _validate_ref(session: AsyncSession, coach_id: int, kind: str, plan_id: int) -> Program:
    p = await session.get(Program, plan_id, populate_existing=True)
    if p is None or p.coach_id != coach_id or p.is_template or p.cycle_id is not None or p.confirmed_at is None:
        raise CycleError("برنامه‌ی انتخاب‌شده در دسترس نیست؛ یک برنامه‌ی ذخیره‌شده‌ی عادی انتخاب کنید.")
    if kind == "workout":
        if not p.items:
            raise CycleError("برنامه‌ی تمرینی انتخاب‌شده حرکت ندارد.")
    else:
        if not nutrition_service.has_content(await nutrition_service.current(session, p.id)):
            raise CycleError("برنامه‌ی انتخاب‌شده بخش برنامه‌ی غذایی ندارد.")
    return p


async def _owned_asset(session: AsyncSession, cycle: TrainingCycle, kind: str, raw: dict,
                       existing_ids: set[int], used_ids: set[int] | None = None) -> Program:
    pid = raw.get("program_id")
    if pid is not None and used_ids and pid in used_ids:
        pid = None   # an owned plan is never shared by two slots; the duplicate gets its own copy
    asset = None
    if pid is not None:
        if pid not in existing_ids:
            raise CycleError("برنامه‌ی داخلی این چرخه پیدا نشد.")
        asset = await session.get(Program, pid, populate_existing=True)
        if asset is None or asset.coach_id != cycle.coach_id or asset.cycle_id != cycle.id:
            raise CycleError("برنامه‌ی داخلی این چرخه پیدا نشد.")
    if asset is None:
        fallback = "برنامه‌ی غذایی چرخه" if kind == "nutrition" else "برنامه‌ی تمرینی چرخه"
        asset = Program(coach_id=cycle.coach_id, cycle_id=cycle.id, athlete_id=None,
                        title=raw.get("title") or fallback, status=ProgramStatus.ACTIVE,
                        confirmed_at=utcnow())
        session.add(asset)
        await session.flush()
    title = raw.get("title") or ("برنامه‌ی غذایی چرخه" if kind == "nutrition" else "برنامه‌ی تمرینی چرخه")
    asset.title = title
    asset.status = ProgramStatus.ACTIVE
    asset.athlete_id = None
    asset.is_template = False
    await ps.set_notes(session, asset, raw.get("notes") or "")
    await session.refresh(asset, ["items", "days"])
    if kind == "workout":
        sessions = raw.get("sessions") or []
        if not isinstance(sessions, list) or not sessions:
            raise CycleError("برنامه‌ی تمرینی داخل چرخه دست‌کم یک جلسه لازم دارد.")
        await ps.apply_sessions(session, asset, sessions, notes_fallback=False)
        if not asset.items:
            raise CycleError("برنامه‌ی تمرینی داخل چرخه حداقل یک حرکت لازم دارد.")
        await nutrition_service.save(session, asset, None)
    else:
        if asset.items:
            await ps.apply_sessions(session, asset, [], notes_fallback=False)
        n = await nutrition_service.save(session, asset, raw.get("nutrition"))
        if not nutrition_service.has_content(n):
            raise CycleError("برنامه‌ی غذایی داخل چرخه دست‌کم یک وعده یا هدف غذایی لازم دارد.")
    await session.flush()
    return asset


async def _replace_structure(session: AsyncSession, cycle: TrainingCycle, data: dict) -> None:
    old_ids = set((await session.execute(select(Program.id).where(Program.cycle_id == cycle.id))).scalars())
    await session.execute(delete(CycleWeek).where(CycleWeek.cycle_id == cycle.id))
    await session.execute(delete(CyclePhase).where(CyclePhase.cycle_id == cycle.id))
    await session.flush()
    phase_ids: dict[str, int] = {}
    for pos, ph in enumerate(data["phases"], 1):
        row = CyclePhase(cycle_id=cycle.id, title=ph["title"], objective=ph["objective"], position=pos)
        session.add(row)
        await session.flush()
        phase_ids[ph["key"]] = row.id
    used_owned: set[int] = set()
    for pos, w in enumerate(data["weeks"], 1):
        workout_id = nutrition_id = None
        for kind, attr, target in (("workout", "workout", "program_id"),
                                   ("nutrition", "nutrition", "nutrition_program_id")):
            slot = w[attr]
            if not slot:
                continue
            if slot["source"] == "ref":
                ref = await _validate_ref(session, cycle.coach_id, kind, slot["plan_id"])
                if target == "program_id":
                    workout_id = ref.id
                else:
                    nutrition_id = ref.id
            else:
                asset = await _owned_asset(session, cycle, kind, slot, old_ids, used_owned)
                used_owned.add(asset.id)
                if target == "program_id":
                    workout_id = asset.id
                else:
                    nutrition_id = asset.id
        session.add(CycleWeek(cycle_id=cycle.id, phase_id=phase_ids.get(w["phase_key"]) if w["phase_key"] else None,
                              position=pos, title=w["title"], notes=w["notes"], start_date=w["start_date"],
                              program_id=workout_id, nutrition_program_id=nutrition_id))
    await session.flush()
    for aid in old_ids - used_owned:
        asset = await session.get(Program, aid, populate_existing=True)
        if asset is not None:
            await plan_links.delete_plan(session, asset)


async def get_for_coach(session: AsyncSession, coach_id: int, cycle_id: int, *, fresh: bool = False) -> TrainingCycle | None:
    c = await session.get(TrainingCycle, cycle_id, populate_existing=fresh)
    return c if c is not None and c.coach_id == coach_id else None


async def create(session: AsyncSession, coach_id: int, body: dict, *, cost_key: str = "cost_cycle_create") -> TrainingCycle:
    request_id = str(body.get("request_id") or "").strip()[:64] or None
    if request_id:
        existing = (await session.execute(select(TrainingCycle).where(
            TrainingCycle.coach_id == coach_id, TrainingCycle.request_id == request_id).limit(1))).scalar_one_or_none()
        if existing is not None:
            return existing
    data = parse_structure(body)
    cost = int(await cfg.get_value(session, cost_key))
    now = utcnow()
    cycle = TrainingCycle(coach_id=coach_id, title=data["title"], notes=data["notes"],
                          start_date=data["start_date"], request_id=request_id, confirmed_at=now,
                          created_at=now, updated_at=now)
    session.add(cycle)
    await session.flush()
    await _replace_structure(session, cycle, data)
    if cost > 0:
        ref = f"cycle_create:{cycle.id}:{cycle.created_at.timestamp():.6f}"[:60]
        if not await credit_service.consume(session, coach_id, ref, amount=cost):
            raise ps.InsufficientCreditError(
                f"اعتبار کافی نیست؛ ساخت این چرخه {credit_service._cost_text(cost)} لازم دارد. "
                + await credit_service.rules(session))
    await session.flush()
    return cycle


async def update(session: AsyncSession, cycle: TrainingCycle, body: dict) -> tuple[TrainingCycle, bool]:
    data = parse_structure(body)
    before = await fingerprint(session, cycle)
    cycle.title, cycle.notes, cycle.start_date = data["title"], data["notes"], data["start_date"]
    await session.flush()
    await _replace_structure(session, cycle, data)
    after = await fingerprint(session, cycle)
    changed = after != before
    if not changed:
        return cycle, False
    edit_id = str(body.get("edit_id") or "").strip()[:40] or None
    cycle.updated_at = utcnow()
    cost = int(await cfg.get_value(session, "cost_cycle_edit"))
    if cost > 0:
        if edit_id:
            prefix = f"cycle_edit:{cycle.id}:"
            ref = (prefix + edit_id)[:60]
            prior = (await session.execute(select(CreditEntry.id).where(CreditEntry.ref == ref))).first()
            if prior is not None:
                # Same edit_id is free only for the already-applied state (no-op above).
                # A real new change under a reused id gets a fresh non-colliding ref.
                room = max(4, 60 - len(prefix) - 1 - 12)
                ref = (prefix + edit_id[:room] + ":" + secrets.token_hex(6))[:60]
        else:
            ref = f"cycle_edit:{cycle.id}:{utcnow().timestamp():.6f}"[:60]
        if not await credit_service.consume(session, cycle.coach_id, ref, amount=cost):
            raise ps.InsufficientCreditError(
                f"اعتبار کافی نیست؛ ویرایش این چرخه {credit_service._cost_text(cost)} لازم دارد. "
                + await credit_service.rules(session))
    await session.flush()
    return cycle, True


async def copy(session: AsyncSession, coach_id: int, source_id: int, body: dict) -> TrainingCycle:
    source = await get_for_coach(session, coach_id, source_id, fresh=True)
    if source is None:
        raise CycleError("چرخه‌ی مبدأ پیدا نشد.")
    payload = await to_payload(session, source)
    title = _title(body.get("title"), MAX_TITLE) or _title((source.title or "") + " (کپی)", MAX_TITLE)
    payload.update({"title": title, "request_id": body.get("request_id")})
    if body.get("notes") is not None:
        payload["notes"] = body.get("notes")
    return await create(session, coach_id, payload, cost_key="cost_cycle_copy")


async def delete_cycle(session: AsyncSession, cycle: TrainingCycle) -> None:
    owned = list((await session.execute(select(Program).where(Program.cycle_id == cycle.id))).scalars())
    await session.execute(delete(CycleWeek).where(CycleWeek.cycle_id == cycle.id))
    await session.execute(delete(CyclePhase).where(CyclePhase.cycle_id == cycle.id))
    await session.flush()
    for asset in owned:
        await plan_links.delete_plan(session, asset)
    await session.delete(cycle)
    await session.flush()


async def touch_references(session: AsyncSession, cycle: TrainingCycle, now=None) -> None:
    """Keep referenced regular plans alive while the cycle is viewed or edited."""
    from app.utils.dates import as_utc
    now = as_utc(now) if now is not None else utcnow()
    rows = (await session.execute(select(CycleWeek.program_id, CycleWeek.nutrition_program_id)
                                  .where(CycleWeek.cycle_id == cycle.id))).all()
    ids = {int(pid) for pair in rows for pid in pair if pid}
    if not ids:
        return
    await session.execute(
        sql_update(Program).where(
            Program.id.in_(ids), Program.cycle_id.is_(None), Program.confirmed_at.is_not(None),
            func.coalesce(Program.share_active_at, Program.created_at) > now - plan_links.IDLE,
        ).values(share_active_at=now)
    )


async def _slot_view(session: AsyncSession, program_id: int | None, *, include_editor: bool) -> dict | None:
    if not program_id:
        return None
    p = await session.get(Program, program_id, populate_existing=True)
    if p is None:
        return None
    n = await nutrition_service.current(session, p.id)
    if p.cycle_id is None:
        return {"source": "ref", "plan_id": p.id, "title": p.title,
                "sessions": max(len(p.days), 1), "items": len(p.items),
                "has_nutrition": nutrition_service.has_content(n)}
    out = {"source": "owned", "program_id": p.id, "title": p.title,
           "sessions": max(len(p.days), 1), "items": len(p.items),
           "has_nutrition": nutrition_service.has_content(n)}
    if include_editor:
        out["data"] = {"title": p.title, "notes": p.notes or "", "sessionsData": _sessions_editor(p),
                       "nutrition": nutrition_service.as_dict(n)}
    return out


async def detail(session: AsyncSession, cycle: TrainingCycle) -> dict:
    phases = list((await session.execute(
        select(CyclePhase).where(CyclePhase.cycle_id == cycle.id)
        .order_by(CyclePhase.position, CyclePhase.id))).scalars())
    weeks = list((await session.execute(
        select(CycleWeek).where(CycleWeek.cycle_id == cycle.id)
        .order_by(CycleWeek.position, CycleWeek.id))).scalars())
    return {
        "id": cycle.id, "title": cycle.title, "notes": cycle.notes or "",
        "start_date": cycle.start_date.isoformat() if cycle.start_date else None,
        "created_at": cycle.created_at, "updated_at": cycle.updated_at,
        "phases": [{"id": p.id, "title": p.title, "objective": p.objective or "", "position": p.position}
                   for p in phases],
        "weeks": [{
            "id": w.id, "position": w.position, "phase_id": w.phase_id,
            "title": w.title or "", "notes": w.notes or "",
            "start_date": w.start_date.isoformat() if w.start_date else None,
            "workout": await _slot_view(session, w.program_id, include_editor=True),
            "nutrition": await _slot_view(session, w.nutrition_program_id, include_editor=True),
        } for w in weeks],
    }


async def to_payload(session: AsyncSession, cycle: TrainingCycle) -> dict:
    data = await detail(session, cycle)
    keys = {p["id"]: f"p{p['id']}" for p in data["phases"]}
    phases = [{"key": keys[p["id"]], "title": p["title"], "objective": p["objective"]} for p in data["phases"]]
    weeks = []
    for w in data["weeks"]:
        slots = {}
        for attr in ("workout", "nutrition"):
            slot = w[attr]
            if not slot:
                slots[attr] = None
            elif slot["source"] == "ref":
                slots[attr] = {"source": "ref", "plan_id": slot["plan_id"]}
            else:
                d = slot.get("data") or {}
                slots[attr] = {"source": "owned", "title": d.get("title") or slot.get("title") or "",
                               "notes": d.get("notes") or "", "sessions": d.get("sessionsData") or [],
                               "nutrition": d.get("nutrition")}
        weeks.append({"phase_key": keys.get(w["phase_id"]) if w["phase_id"] else None,
                      "title": w["title"], "notes": w["notes"], "start_date": w["start_date"],
                      "workout": slots["workout"], "nutrition": slots["nutrition"]})
    return {"title": cycle.title, "notes": cycle.notes or "",
            "start_date": data["start_date"], "phases": phases, "weeks": weeks}


async def list_for_coach(session: AsyncSession, coach_id: int, *, limit: int = 100) -> list[TrainingCycle]:
    return list((await session.execute(
        select(TrainingCycle).where(TrainingCycle.coach_id == coach_id)
        .order_by(TrainingCycle.updated_at.desc(), TrainingCycle.id.desc()).limit(limit))).scalars())


async def counts(session: AsyncSession, cycle_ids: list[int]) -> dict[int, dict[str, int]]:
    if not cycle_ids:
        return {}
    phases = dict((await session.execute(
        select(CyclePhase.cycle_id, func.count()).where(CyclePhase.cycle_id.in_(cycle_ids))
        .group_by(CyclePhase.cycle_id))).all())
    rows = (await session.execute(
        select(CycleWeek.cycle_id, func.count(),
               func.coalesce(func.sum(case((CycleWeek.program_id.is_not(None), 1), else_=0)), 0),
               func.coalesce(func.sum(case((CycleWeek.nutrition_program_id.is_not(None), 1), else_=0)), 0),
               func.coalesce(func.sum(case((or_(CycleWeek.program_id.is_not(None),
                                                CycleWeek.nutrition_program_id.is_not(None)), 1), else_=0)), 0))
        .where(CycleWeek.cycle_id.in_(cycle_ids)).group_by(CycleWeek.cycle_id))).all()
    wk = {cid: (int(total or 0), int(w or 0), int(n or 0), int(f or 0)) for cid, total, w, n, f in rows}
    return {cid: {"phases": int(phases.get(cid, 0)), "weeks": wk.get(cid, (0, 0, 0, 0))[0],
                  "workout_weeks": wk.get(cid, (0, 0, 0, 0))[1],
                  "nutrition_weeks": wk.get(cid, (0, 0, 0, 0))[2],
                  "filled_weeks": wk.get(cid, (0, 0, 0, 0))[3],
                  "empty_weeks": wk.get(cid, (0, 0, 0, 0))[0] - wk.get(cid, (0, 0, 0, 0))[3]}
            for cid in cycle_ids}


async def public_programs(session: AsyncSession, cycle: TrainingCycle):
    """Ordered (week, workout program, nutrition program) for public rendering and media indexing."""
    weeks = list((await session.execute(
        select(CycleWeek).where(CycleWeek.cycle_id == cycle.id)
        .order_by(CycleWeek.position, CycleWeek.id))).scalars())
    out = []
    for w in weeks:
        workout = await session.get(Program, w.program_id, populate_existing=True) if w.program_id else None
        nutrition = await session.get(Program, w.nutrition_program_id, populate_existing=True) if w.nutrition_program_id else None
        out.append((w, workout, nutrition))
    return out
