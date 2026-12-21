"""برنامه = فهرست مرتب حرکات (بدون روز/هفته اجباری). همه‌ی جزئیات هر حرکت اختیاری است."""
from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Athlete, CoachAthlete, Exercise, Program, ProgramItem, ProgramStatus, WorkoutLog,
)
from app.utils.dates import utcnow

MAX_ITEMS = 60
DEFAULT_TITLE = "برنامه جدید"
NOTES_MAX = 1000
ITEM_NOTES_MAX = 500


class ProgramError(Exception):
    pass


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


async def get_for_coach(session: AsyncSession, coach_id: int, program_id: int, *, fresh=False) -> Program | None:
    p = await session.get(Program, program_id, populate_existing=fresh)
    return p if p and p.coach_id == coach_id else None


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


# ---------------- حرکات ----------------
def selected_ids(p: Program) -> set[int]:
    return {it.exercise_id for it in p.items if it.exercise_id is not None}


def item_of(p: Program, item_id: int) -> ProgramItem:
    for it in p.items:
        if it.id == item_id:
            return it
    raise ProgramError("حرکت پیدا نشد.")


async def _renumber(session: AsyncSession, p: Program) -> None:
    await session.refresh(p, ["items"])
    for i, it in enumerate(p.items, 1):
        it.position = i
    await session.flush()


async def add_exercise(session: AsyncSession, p: Program, exercise: Exercise) -> ProgramItem:
    if exercise.coach_id is not None or exercise.is_archived:
        raise ProgramError("این حرکت در کتابخانه‌ی مرکزی نیست.")
    if len(p.items) >= MAX_ITEMS:
        raise ProgramError(f"حداکثر {MAX_ITEMS} حرکت در هر برنامه.")
    item = ProgramItem(program_id=p.id, position=len(p.items) + 1, exercise_id=exercise.id,
                       exercise_name=exercise.name)
    session.add(item)
    await session.flush()
    await session.refresh(item, ["exercise"])
    await session.refresh(p, ["items"])
    return item


async def toggle_exercise(session: AsyncSession, p: Program, exercise: Exercise) -> bool:
    """انتخاب/لغو انتخاب با یک ضربه. True = اضافه شد، False = حذف شد (آخرین نمونه)."""
    existing = [it for it in p.items if it.exercise_id == exercise.id]
    if existing:
        await remove_item(session, p, existing[-1].id)
        return False
    await add_exercise(session, p, exercise)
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
    if not 0 <= j < len(items):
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


# ---------------- مشخصات و چرخه‌ی عمر ----------------
async def set_title(session: AsyncSession, p: Program, title: str) -> None:
    title = " ".join((title or "").split())[:120]
    if len(title) < 2:
        raise ProgramError("نام برنامه خیلی کوتاه است.")
    p.title = title
    await session.flush()


async def set_notes(session: AsyncSession, p: Program, notes: str | None) -> None:
    p.notes = (notes or "").strip()[:NOTES_MAX] or None
    await session.flush()


async def complete(session: AsyncSession, p: Program) -> None:
    """«تأیید و ذخیره». هیچ خروجی‌ای خودکار ساخته نمی‌شود؛ مربی فرمت را جداگانه انتخاب می‌کند.

    برنامه‌ی مستقل ذخیره می‌شود (ACTIVE)؛ برنامه‌ی ورزشکار تا «انتشار» پیش‌نویسِ تأییدشده می‌ماند."""
    if not p.items:
        raise ProgramError("حداقل یک حرکت انتخاب کنید.")
    if not is_named(p):
        raise ProgramError("ابتدا نام برنامه را وارد کنید.")
    if p.confirmed_at is None:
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
    await session.delete(program)
    await session.flush()


# ---------------- فهرست‌ها ----------------
async def start_draft(session: AsyncSession, coach_id: int, athlete_id: int | None) -> Program:
    """شروع ساخت. اگر همین مربی پیش‌نویس خالیِ تأییدنشده‌ی هم‌نوع دارد همان را باز می‌کند تا پیش‌نویس‌های خالی انباشته نشوند."""
    stmt = (select(Program).where(Program.coach_id == coach_id, Program.status == ProgramStatus.DRAFT,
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
    stmt = select(Program).where(Program.coach_id == coach_id,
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
async def log_workout(session: AsyncSession, athlete_id: int, program: Program) -> WorkoutLog:
    """ثبت انجام یک جلسه از برنامه (کل برنامه؛ روز اجباری نیست)."""
    log = WorkoutLog(athlete_id=athlete_id, program_id=program.id, day_id=None, day_title=program.title[:120])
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
