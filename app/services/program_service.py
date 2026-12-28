"""برنامه = یک یا چند «جلسه»ی مستقل، هر کدام فهرست مرتب حرکات (بدون تاریخ/روز/هفته). جزئیات اختیاری است.

برنامه‌ی تک‌جلسه‌ای ردیف ProgramDay ندارد. در برنامه‌ی چندجلسه‌ای هر حرکت day_id دارد و
position سراسری به ترتیب جلسه‌ها پیوسته می‌ماند.
"""
from __future__ import annotations

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Athlete, CoachAthlete, Exercise, Program, ProgramDay, ProgramItem, ProgramStatus, WorkoutLog,
)
from app.services import credit_service, exercise_service as es, nutrition_service, settings_service as cfg
from app.utils.dates import as_utc, utcnow

MAX_ITEMS = 60
DEFAULT_TITLE = "برنامه جدید"
NOTES_MAX = 1000
ITEM_NOTES_MAX = 500
MAX_SESSIONS = 10
SESSION_TITLE_MAX = 80
MAX_TEMPLATES = 20
_FA = str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹")


class ProgramError(Exception):
    pass


class InsufficientCreditError(ProgramError):
    """The coach has no credit for this plan action."""


# ---------------- ساخت و دسترسی ----------------
async def create_draft(session: AsyncSession, coach_id: int, athlete_id: int | None,
                       title: str = DEFAULT_TITLE) -> Program:
    """athlete_id=None → برنامه‌ی مستقل. اگر ورزشکار داده شود باید متعلق به همین مربی باشد (بررسی در سرویس)."""
    if athlete_id is not None and await athlete_of_coach(session, coach_id, athlete_id) is None:
        raise ProgramError("این ورزشکار متعلق به شما نیست.")
    p = Program(coach_id=coach_id, athlete_id=athlete_id, title=title)
    session.add(p)
    await session.flush()
    await session.refresh(p, ["items", "days"])
    return p


async def get_for_coach(session: AsyncSession, coach_id: int, program_id: int, *, fresh=False,
                        include_templates: bool = False, include_cycle_assets: bool = False) -> Program | None:
    p = await session.get(Program, program_id, populate_existing=fresh)
    if not p or p.coach_id != coach_id:
        return None
    if not include_templates and p.is_template:
        return None
    if not include_cycle_assets and p.cycle_id is not None:
        return None
    return p


# ---------------- هویت ورزشکار برنامه ----------------
def athlete_display(p: Program, athlete: Athlete | None = None) -> str:
    """نام ورزشکار: اول اطلاعات ثبت‌شده روی برنامه، سپس حساب ورزشکار قدیمی."""
    if p.athlete_name:
        return p.athlete_name
    if athlete is not None:
        return athlete.user.full_name or athlete.user.username or f"ورزشکار {athlete.id}"
    return ""


async def athlete_of_program(session: AsyncSession, p: Program) -> Athlete | None:
    return await session.get(Athlete, p.athlete_id) if p.athlete_id is not None else None


def athlete_identity(p: Program, new_name: str | None = None) -> str:
    """شناسه‌ی منطقی ورزشکار برای تشخیص «واگذاری به ورزشکار دیگر»."""
    if p.athlete_id is not None:
        return f"id:{p.athlete_id}"
    name = p.athlete_name if new_name is None else new_name
    return "name:" + " ".join((name or "").split()).lower() if (name or "").strip() else ""


async def set_athlete_info(session: AsyncSession, p: Program, *, name: str | None = None,
                           weight: str | None = None, height: str | None = None,
                           notes: str | None = None) -> None:
    if name is not None:
        clean = " ".join(str(name).split())[:120]
        p.athlete_name = clean or None
    p.athlete_weight = (" ".join(str(weight).split())[:20] or None) if weight is not None else p.athlete_weight
    p.athlete_height = (" ".join(str(height).split())[:20] or None) if height is not None else p.athlete_height
    if notes is not None:
        p.athlete_notes = str(notes).strip()[:1000] or None
    await session.flush()


async def charge_edit(session: AsyncSession, p: Program, token: str | None = None) -> bool:
    """مصرف هزینه‌ی تنظیم‌شده برای یک ویرایش موفق برنامه‌ی ذخیره‌شده؛ با ref یکتا idempotent است.

    اگر موجودی کافی نباشد ProgramError می‌دهد. هزینه‌ی صفر رایگان است. برای برنامه‌ی در حال ساخت چیزی مصرف نمی‌شود.
    """
    if p.confirmed_at is None:
        return False
    cost = int(await cfg.get_value(session, "cost_plan_edit"))
    if cost <= 0:
        return False
    ref = "edit:" + (p.id and str(p.id)) + ":" + (token or f"{utcnow().timestamp():.6f}")
    if not await credit_service.consume(session, p.coach_id, ref[:60], amount=cost):
        raise InsufficientCreditError(
            f"برای ویرایش این برنامه {credit_service._cost_text(cost)} لازم است. " + await credit_service.rules(session))
    return True


async def update_athlete_info(session: AsyncSession, p: Program, *, name: str, weight: str | None = None,
                              height: str | None = None, notes: str | None = None,
                              charge: bool = True, edit_token: str | None = None) -> bool:
    """ثبت/ویرایش اطلاعات ورزشکار. هر ویرایش برنامه‌ی ذخیره‌شده ۱ اعتبار می‌خواهد.

    خروجی: True اگر ۱ اعتبار مصرف شد.
    """
    clean_name = " ".join(str(name or "").split())[:120]
    athlete = await athlete_of_program(session, p)
    current = athlete_display(p, athlete)
    if p.confirmed_at is not None and len(clean_name) < 2:
        raise ProgramError("نام ورزشکار را وارد کنید.")
    if p.athlete_id is not None and clean_name != current:
        p.athlete_id = None
    await set_athlete_info(session, p, name=clean_name, weight=weight, height=height, notes=notes)
    charged = False
    if charge:
        charged = await charge_edit(session, p, edit_token)
    if p.confirmed_at is not None:
        from app.services import plan_links
        plan_links.touch(p)
    return charged


async def _copy_content(session: AsyncSession, p: Program, source: Program) -> None:
    """Copy sessions, exercises and nutrition from source into a draft program."""
    if source.days:
        await set_session_count(session, p, len(source.days))
        for i, (_, day, items) in enumerate(sessions(source, with_empty=True)):
            target_day = p.days[i].id if p.days else None
            if target_day:
                await set_session(session, p, target_day, title=day.title if day else "",
                                  notes=day.notes if day else "")
            for it in items:
                ex = it.exercise
                if ex is None or ex.coach_id is not None or ex.is_archived:
                    continue   # حرکت غیرفعال/حذف‌شده کپی نمی‌شود
                new_item = await add_exercise(session, p, ex, target_day)
                await update_item(session, p, new_item.id, sets=it.sets, reps=it.reps,
                                  rest_seconds=it.rest_seconds, notes=it.notes)
    else:
        for it in source.items:
            ex = it.exercise
            if ex is None or ex.coach_id is not None or ex.is_archived:
                continue
            new_item = await add_exercise(session, p, ex)
            await update_item(session, p, new_item.id, sets=it.sets, reps=it.reps,
                              rest_seconds=it.rest_seconds, notes=it.notes)
    await nutrition_service.copy(session, source, p)
    await session.flush()


async def copy_plan(session: AsyncSession, coach_id: int, source: Program) -> Program:
    """کپی برنامه به پیش‌نویس تازه‌ی تأییدنشده؛ مصرف اعتبار هنگام «تأیید و ذخیره» انجام می‌شود."""
    title = (source.title[:112] + " (کپی)").strip() if source.title else "برنامه جدید"
    p = await create_draft(session, coach_id, None, title)
    p.notes = source.notes
    p.athlete_name, p.athlete_weight = source.athlete_name, source.athlete_weight
    p.athlete_height, p.athlete_notes = source.athlete_height, source.athlete_notes
    await _copy_content(session, p, source)
    return p


# ---------------- reusable templates ----------------
async def save_as_template(session: AsyncSession, coach_id: int, source: Program) -> Program:
    """Save a plan snapshot as a reusable template. Templates cost no credit and are not listed as plans."""
    if source.coach_id != coach_id or source.is_template:
        raise ProgramError("برنامه‌ی مبدأ پیدا نشد.")
    nutrition = await nutrition_service.current(session, source.id)
    if not source.items and not nutrition_service.has_content(nutrition):
        raise ProgramError("این برنامه محتوایی برای ذخیره به‌عنوان قالب ندارد.")
    count = (await session.execute(select(func.count()).select_from(Program).where(
        Program.coach_id == coach_id, Program.is_template.is_(True)))).scalar_one()
    if count >= MAX_TEMPLATES:
        raise ProgramError(f"حداکثر {MAX_TEMPLATES} قالب ذخیره می‌شود؛ یک قالب قدیمی را حذف کنید.")
    title = " ".join((source.title or "").split())[:120] or "قالب برنامه"
    p = await create_draft(session, coach_id, None, title)
    p.notes = source.notes
    p.is_template = True
    p.status = ProgramStatus.ACTIVE
    p.confirmed_at = utcnow()
    await _copy_content(session, p, source)
    await session.flush()
    return p


async def list_templates(session: AsyncSession, coach_id: int) -> list[Program]:
    return list((await session.execute(
        select(Program).where(Program.coach_id == coach_id, Program.is_template.is_(True))
        .order_by(Program.updated_at.desc(), Program.id.desc()).limit(50))).scalars().all())


async def get_template(session: AsyncSession, coach_id: int, template_id: int) -> Program | None:
    p = await session.get(Program, template_id, populate_existing=True)
    return p if p and p.coach_id == coach_id and p.is_template else None


async def delete_template(session: AsyncSession, coach_id: int, template_id: int) -> None:
    t = await get_template(session, coach_id, template_id)
    if t is None:
        raise ProgramError("قالب پیدا نشد.")
    from app.services import plan_links
    await plan_links.delete_plan(session, t)


async def get_for_athlete(session: AsyncSession, athlete_id: int, program_id: int) -> Program | None:
    """ورزشکار فقط برنامه‌ی منتشرشده‌ی خودش را می‌بیند (پیش‌نویس نه)."""
    p = await session.get(Program, program_id)
    if p and p.athlete_id == athlete_id and p.status != ProgramStatus.DRAFT:
        return p
    return None


def is_named(p: Program) -> bool:
    return bool(p.title) and p.title != DEFAULT_TITLE


def is_building(p: Program) -> bool:
    """هنوز تأیید و ذخیره نشده (مرحله‌ی ساخت)."""
    return p.confirmed_at is None


# ---------------- جلسه‌ها ----------------
def session_label(n: int, day: ProgramDay | None) -> str:
    base = f"جلسه {str(n).translate(_FA)}"
    return f"{base}: {day.title}" if day is not None and day.title else base


def session_items(p: Program, day_id: int | None) -> list[ProgramItem]:
    """حرکات یک جلسه؛ day_id=None در برنامه‌ی تک‌جلسه‌ای یعنی همه."""
    if not p.days:
        return list(p.items)
    known = {d.id for d in p.days}
    first = p.days[0].id     # حرکتِ بی‌جلسه (داده‌ی قدیمی) در جلسه‌ی اول دیده می‌شود
    return [it for it in p.items if (it.day_id if it.day_id in known else first) == day_id]


def sessions(p: Program, *, with_empty: bool = False) -> list[tuple[int, ProgramDay | None, list[ProgramItem]]]:
    """[(شماره، جلسه، حرکات)]. برنامه‌ی تک‌جلسه‌ای: [(1, None, همه)]."""
    if not p.days:
        return [(1, None, list(p.items))]
    rows = [(d, session_items(p, d.id)) for d in p.days]
    return [(n, d, items) for n, (d, items) in enumerate([r for r in rows if with_empty or r[1]], 1)]


def day_of(p: Program, day_id: int) -> ProgramDay:
    for d in p.days:
        if d.id == day_id:
            return d
    raise ProgramError("این جلسه دیگر وجود ندارد.")


async def set_session_count(session: AsyncSession, p: Program, count: int) -> None:
    """در شروع ساخت (هنوز حرکتی نیست). ۱ = برنامه‌ی ساده، بدون ردیف جلسه."""
    if p.items:
        raise ProgramError("برنامه حرکت دارد؛ از «افزودن جلسه» استفاده کنید.")
    if not 1 <= count <= MAX_SESSIONS:
        raise ProgramError("تعداد جلسه نامعتبر است.")
    await _drop_days(session, list(p.days))
    if count > 1:
        session.add_all([ProgramDay(program_id=p.id, position=i, title="") for i in range(1, count + 1)])
    await session.flush()
    await session.refresh(p, ["days"])


async def add_session(session: AsyncSession, p: Program) -> ProgramDay:
    if len(p.days) >= MAX_SESSIONS:
        raise ProgramError(f"حداکثر {MAX_SESSIONS} جلسه در هر برنامه.")
    if not p.days:   # برنامه‌ی تک‌جلسه‌ای: حرکات موجود «جلسه ۱» می‌شوند
        first = ProgramDay(program_id=p.id, position=1, title="")
        session.add(first)
        await session.flush()
        for it in p.items:
            it.day_id = first.id
        await session.refresh(p, ["days"])
    day = ProgramDay(program_id=p.id, position=max(d.position for d in p.days) + 1, title="")
    session.add(day)
    await session.flush()
    await session.refresh(p, ["days"])
    return day


async def _drop_days(session: AsyncSession, days: list[ProgramDay]) -> None:
    for d in days:   # گزارش تمرین می‌ماند (عنوانش را جداگانه دارد)
        await session.execute(update(WorkoutLog).where(WorkoutLog.day_id == d.id).values(day_id=None))
        await session.delete(d)
    await session.flush()


async def remove_session(session: AsyncSession, p: Program, day_id: int) -> None:
    day = day_of(p, day_id)
    if len(p.days) < 2:
        raise ProgramError("برنامه باید دست‌کم یک جلسه داشته باشد.")
    for it in session_items(p, day_id):
        p.items.remove(it)
    await session.flush()
    await _drop_days(session, [day])
    await session.refresh(p, ["days"])
    only = p.days[0] if len(p.days) == 1 else None
    if only is not None and not only.title and not only.notes:   # دوباره برنامه‌ی ساده
        for it in p.items:
            it.day_id = None
        await session.flush()
        await _drop_days(session, [only])
        await session.refresh(p, ["days"])
    await _renumber(session, p)


async def set_session(session: AsyncSession, p: Program, day_id: int, **fields) -> None:
    day = day_of(p, day_id)
    if "title" in fields:
        day.title = " ".join((fields["title"] or "").split())[:SESSION_TITLE_MAX]
    if "notes" in fields:
        day.notes = (fields["notes"] or "").strip()[:NOTES_MAX] or None
    await session.flush()


def _require_filled(p: Program) -> None:
    for n, day, items in sessions(p, with_empty=True):
        if not items:
            raise ProgramError(f"«{session_label(n, day)}» هنوز حرکتی ندارد.")


# ---------------- حرکات ----------------
def selected_ids(p: Program, day_id: int | None = None) -> set[int]:
    return {it.exercise_id for it in session_items(p, day_id) if it.exercise_id is not None}


def item_of(p: Program, item_id: int) -> ProgramItem:
    for it in p.items:
        if it.id == item_id:
            return it
    raise ProgramError("حرکت پیدا نشد.")


async def _renumber(session: AsyncSession, p: Program) -> None:
    await session.refresh(p, ["items"])
    order = {d.id: i for i, d in enumerate(p.days)}
    for i, it in enumerate(sorted(p.items, key=lambda x: (order.get(x.day_id, 0), x.position, x.id)), 1):
        it.position = i
    await session.flush()
    await session.refresh(p, ["items"])


async def add_exercise(session: AsyncSession, p: Program, exercise: Exercise,
                       day_id: int | None = None, *, allow_archived: bool = False) -> ProgramItem:
    if exercise.coach_id is not None or (exercise.is_archived and not allow_archived):
        raise ProgramError("این حرکت در کتابخانه‌ی مرکزی نیست.")
    if p.days:
        day_id = day_of(p, day_id).id if day_id else p.days[0].id
    else:
        day_id = None
    if len(session_items(p, day_id)) >= MAX_ITEMS:
        raise ProgramError(f"حداکثر {MAX_ITEMS} حرکت در هر جلسه.")
    item = ProgramItem(program_id=p.id, day_id=day_id, position=len(p.items) + 1, exercise_id=exercise.id,
                       exercise_name=exercise.name)
    session.add(item)
    await session.flush()
    await session.refresh(item, ["exercise"])
    await _renumber(session, p)
    return item


async def toggle_exercise(session: AsyncSession, p: Program, exercise: Exercise, day_id: int | None = None) -> bool:
    """انتخاب/لغو انتخاب با یک ضربه، در همان جلسه. True = اضافه شد، False = حذف شد (آخرین نمونه)."""
    existing = [it for it in session_items(p, day_id) if it.exercise_id == exercise.id]
    if existing:
        await remove_item(session, p, existing[-1].id)
        return False
    await add_exercise(session, p, exercise, day_id)
    return True


async def remove_item(session: AsyncSession, p: Program, item_id: int) -> None:
    item = item_of(p, item_id)
    p.items.remove(item)  # delete-orphan
    await session.flush()
    await _renumber(session, p)


async def move_item(session: AsyncSession, p: Program, item_id: int, delta: int) -> bool:
    """جابه‌جایی یک خانه بالا (-1) یا پایین (+1). False اگر حرکتی انجام نشد (لبه‌ی فهرست)."""
    items = list(p.items)
    idx = next((i for i, it in enumerate(items) if it.id == item_id), None)
    if idx is None:
        raise ProgramError("حرکت پیدا نشد.")
    j = idx + delta
    if not 0 <= j < len(items) or items[j].day_id != items[idx].day_id:   # جابه‌جایی داخل همان جلسه
        return False
    items[idx], items[j] = items[j], items[idx]
    for i, it in enumerate(items, 1):
        it.position = i
    await session.flush()
    await session.refresh(p, ["items"])
    return True


async def update_item(session: AsyncSession, p: Program, item_id: int, **fields) -> ProgramItem:
    """فقط فیلدهای داده‌شده تغییر می‌کنند؛ None یعنی پاک‌کردن. متن آزاد (notes) بدون تفسیر ذخیره می‌شود."""
    item = item_of(p, item_id)
    for k, v in fields.items():
        if k not in {"sets", "reps", "rest_seconds", "notes"}:
            raise ProgramError("فیلد نامعتبر.")
        if k == "notes" and v is not None:
            v = v.strip()[:ITEM_NOTES_MAX] or None
        setattr(item, k, v)
    await session.flush()
    return item


async def apply_sessions(session: AsyncSession, p: Program, sessions, notes_fallback=None) -> None:
    """جایگزینی کامل جلسه‌ها/حرکات از ساختار ویرایشگر یا چرخه (حرکات بایگانی‌شده‌ی قبلی حفظ می‌شوند)."""
    if not isinstance(sessions, list) or not 0 <= len(sessions) <= MAX_SESSIONS:
        raise ProgramError(f"حداکثر {MAX_SESSIONS} جلسه مجاز است.")
    await session.refresh(p, ["items", "days"])
    kept = {it.exercise_id: it.exercise for it in p.items
            if it.exercise is not None and it.exercise.coach_id is None}
    for it in list(p.items):
        p.items.remove(it)   # delete-orphan
    await session.flush()
    await session.refresh(p, ["items", "days"])
    if p.days:
        await _drop_days(session, list(p.days))
    await session.refresh(p, ["items", "days"])
    if len(sessions) > 1:
        await set_session_count(session, p, len(sessions))
    for idx, data in enumerate(sessions):
        if not isinstance(data, dict):
            raise ProgramError("ساختار جلسه نامعتبر است.")
        day_id = p.days[idx].id if p.days else None
        if day_id:
            await set_session(session, p, day_id, title=str(data.get("title") or ""),
                              notes=str(data.get("notes") or ""))
        elif notes_fallback is False and data.get("notes"):
            await set_notes(session, p, str(data["notes"]))
        items = data.get("items") or []
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise ProgramError(f"تعداد حرکات هر جلسه حداکثر {MAX_ITEMS} است.")
        for it in items:
            if not isinstance(it, dict):
                raise ProgramError("ساختار حرکت نامعتبر است.")
            try:
                ex_id = int(it.get("id") or it.get("exercise_id") or 0)
            except (TypeError, ValueError):
                raise ProgramError("شناسه‌ی حرکت نامعتبر است.") from None
            ex = await es.get_central(session, ex_id) or kept.get(ex_id)
            if ex is None:
                raise ProgramError("یکی از حرکات دیگر در کتابخانه نیست.")
            item = await add_exercise(session, p, ex, day_id, allow_archived=ex_id in kept)
            sets = str(it.get("sets") or "").strip()
            rest = str(it.get("rest") or it.get("rest_seconds") or "").strip()
            reps = str(it.get("reps") or "").strip()[:30] or None
            note = str(it.get("notes") or "").strip()[:ITEM_NOTES_MAX] or None
            await update_item(
                session, p, item.id,
                sets=min(max(int(sets), 1), 99) if sets.isdigit() else None,
                reps=reps, rest_seconds=min(int(rest), 3600) if rest.isdigit() else None, notes=note)
    await session.flush()


# ---------------- مشخصات و چرخه‌ی عمر ----------------
async def set_title(session: AsyncSession, p: Program, title: str, *, charge: bool = False,
                    edit_token: str | None = None) -> None:
    title = " ".join((title or "").split())[:120]
    if len(title) < 2:
        raise ProgramError("نام برنامه خیلی کوتاه است.")
    p.title = title
    if charge:
        await charge_edit(session, p, edit_token)
    await session.flush()


async def set_notes(session: AsyncSession, p: Program, notes: str | None) -> None:
    p.notes = (notes or "").strip()[:NOTES_MAX] or None
    await session.flush()


async def complete(session: AsyncSession, p: Program, *, cost_key: str = "cost_plan_create") -> None:
    """«تأیید و ذخیره». هیچ خروجی‌ای خودکار ساخته نمی‌شود؛ مربی فرمت را جداگانه انتخاب می‌کند.

    برنامه‌ی مستقل ذخیره می‌شود (ACTIVE)؛ برنامه‌ی ورزشکار تا «انتشار» پیش‌نویسِ تأییدشده می‌ماند.
    هزینه‌ی ساخت از تنظیمات پنل مدیریت خوانده می‌شود و صفر یعنی رایگان.
    """
    nutrition = await nutrition_service.current(session, p.id) if p.id is not None else None
    if not p.items and not nutrition_service.has_content(nutrition):
        raise ProgramError("حداقل یک حرکت یا یک بخش غذایی ثبت کنید.")
    if not is_named(p):
        raise ProgramError("ابتدا نام برنامه را وارد کنید.")
    if p.items:
        _require_filled(p)
    if p.confirmed_at is None:
        cost = int(await cfg.get_value(session, cost_key))
        if cost > 0 and not await credit_service.consume(
                session, p.coach_id, f"plan:{p.id}:{p.created_at.timestamp():.6f}", amount=cost):
            raise InsufficientCreditError(
                f"اعتبار کافی نیست؛ ساخت این برنامه {credit_service._cost_text(cost)} لازم دارد. "
                + await credit_service.rules(session))
        p.confirmed_at = utcnow()
    if p.athlete_id is None and p.status == ProgramStatus.DRAFT:
        p.status = ProgramStatus.ACTIVE
    await session.flush()


async def publish(session: AsyncSession, program: Program) -> None:
    if program.athlete_id is None:
        raise ProgramError("برنامه‌ی مستقل به ورزشکار اختصاص داده نشده و قابل انتشار نیست؛ از آن PDF، Excel یا TXT بگیرید.")
    if not program.items:
        raise ProgramError("برنامه باید حداقل یک حرکت داشته باشد.")
    if not is_named(program) or program.confirmed_at is None:
        raise ProgramError("ابتدا برنامه را تأیید و ذخیره کنید.")
    # برنامه‌ی فعال قبلی همان ورزشکار بایگانی می‌شود (حذف نه)
    prev = (await session.execute(
        select(Program).where(Program.athlete_id == program.athlete_id,
                              Program.status == ProgramStatus.ACTIVE, Program.id != program.id)
    )).scalars().all()
    for p in prev:
        p.status = ProgramStatus.ARCHIVED
    program.status = ProgramStatus.ACTIVE
    program.published_at = utcnow()
    await session.flush()


async def archive(session: AsyncSession, program: Program) -> None:
    program.status = ProgramStatus.ARCHIVED
    await session.flush()


async def delete_draft(session: AsyncSession, program: Program) -> None:
    if program.status != ProgramStatus.DRAFT:
        raise ProgramError("فقط پیش‌نویس حذف می‌شود.")
    for it in list(program.items):
        await session.delete(it)
    await session.flush()
    await session.refresh(program, ["days"])
    await _drop_days(session, list(program.days))
    await session.delete(program)
    await session.flush()


# ---------------- فهرست‌ها ----------------
async def start_draft(session: AsyncSession, coach_id: int, athlete_id: int | None) -> Program:
    """شروع ساخت. اگر همین مربی پیش‌نویس خالیِ تأییدنشده‌ی هم‌نوع دارد همان را باز می‌کند تا پیش‌نویس‌های خالی انباشته نشوند."""
    stmt = (select(Program).where(Program.coach_id == coach_id, Program.is_template.is_(False),
                                  Program.cycle_id.is_(None), Program.status == ProgramStatus.DRAFT,
                                  Program.confirmed_at.is_(None), ~Program.items.any())
            .order_by(Program.id.desc()).limit(1))
    stmt = stmt.where(Program.athlete_id.is_(None) if athlete_id is None else Program.athlete_id == athlete_id)
    existing = (await session.execute(stmt)).scalar_one_or_none()
    if existing is not None and athlete_id is not None:
        if await athlete_of_coach(session, coach_id, athlete_id) is None:
            raise ProgramError("این ورزشکار متعلق به شما نیست.")
    return existing or await create_draft(session, coach_id, athlete_id)


async def list_for_coach(session: AsyncSession, coach_id: int, *, athlete_id: int | None = None,
                         standalone: bool | None = None, offset: int = 0, limit: int = 8):
    """standalone: True فقط مستقل، False فقط ورزشکارمحور، None همه."""
    # پیش‌نویس خالی و دست‌نخورده در فهرست نمایش داده نمی‌شود
    stmt = select(Program).where(Program.coach_id == coach_id, Program.is_template.is_(False),
                                 Program.cycle_id.is_(None),
                                 or_(Program.status != ProgramStatus.DRAFT, Program.items.any()))
    if athlete_id:
        stmt = stmt.where(Program.athlete_id == athlete_id)
    elif standalone is True:
        stmt = stmt.where(Program.athlete_id.is_(None))
    elif standalone is False:
        stmt = stmt.where(Program.athlete_id.is_not(None))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(Program.id.desc()).offset(offset).limit(limit))).scalars().all()
    return rows, total


async def active_for_athlete(session: AsyncSession, athlete_id: int) -> Program | None:
    return (await session.execute(
        select(Program).where(Program.athlete_id == athlete_id, Program.status == ProgramStatus.ACTIVE)
        .order_by(Program.id.desc()).limit(1)
    )).scalar_one_or_none()


async def coach_athletes(session: AsyncSession, coach_id: int, *, offset: int = 0, limit: int = 8):
    stmt = (select(Athlete).join(CoachAthlete, CoachAthlete.athlete_id == Athlete.id)
            .where(CoachAthlete.coach_id == coach_id))
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    rows = (await session.execute(stmt.order_by(Athlete.id).offset(offset).limit(limit))).scalars().all()
    return rows, total


async def athlete_of_coach(session: AsyncSession, coach_id: int, athlete_id: int) -> Athlete | None:
    return (await session.execute(
        select(Athlete).join(CoachAthlete, CoachAthlete.athlete_id == Athlete.id)
        .where(CoachAthlete.coach_id == coach_id, Athlete.id == athlete_id)
    )).scalar_one_or_none()


# ---------------- ثبت تمرین ورزشکار ----------------
async def log_workout(session: AsyncSession, athlete_id: int, program: Program,
                      day: ProgramDay | None = None, label: str = "") -> WorkoutLog:
    """ثبت انجام یک جلسه از برنامه."""
    title = f"{program.title} — {label}" if day is not None else program.title
    log = WorkoutLog(athlete_id=athlete_id, program_id=program.id, day_id=day.id if day else None,
                     day_title=title[:120])
    session.add(log)
    await session.flush()
    return log


async def recent_logs(session: AsyncSession, athlete_id: int, limit: int = 15):
    return (await session.execute(
        select(WorkoutLog).where(WorkoutLog.athlete_id == athlete_id)
        .order_by(WorkoutLog.completed_at.desc()).limit(limit)
    )).scalars().all()


async def log_count(session: AsyncSession, athlete_id: int) -> int:
    return (await session.execute(
        select(func.count()).select_from(WorkoutLog).where(WorkoutLog.athlete_id == athlete_id)
    )).scalar_one()
