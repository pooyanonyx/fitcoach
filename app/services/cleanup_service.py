"""پاک‌سازی: برنامه‌های منقضی و فایل‌های یتیم. بدون تایمر در حافظه؛ هر اجرا فقط از دیتابیس/دیسک تصمیم می‌گیرد،
بارها اجرا شدنش بی‌خطر است و اجرای جاافتاده در اجرای بعدی جبران می‌شود."""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import and_, delete, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    NutritionItem, NutritionMeal, NutritionPlan, PlanLinkVisit,
    ActivationCode, Athlete, CodeStatus, Coach, CoachAthlete, CyclePhase, CycleWeek, Exercise, Invoice, Program,
    ProgramDay, ProgramItem, InvoiceStatus, Plan, Role, Subscription, TrainingCycle, User, WorkoutLog,
)
from app.services import cycle_service, plan_links, subscription_service
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, utcnow

log = logging.getLogger(__name__)
ORPHAN_AGE = timedelta(hours=24)   # فایل تازه ممکن است هنوز در حال آپلود/ثبت باشد
NOTICE = ("برنامه‌ها تا پایان اشتراک مربی فعال می‌مانند؛ اگر ۱۰ روز بازدید انسانی نداشته باشند منقضی و حذف می‌شوند. "
          "با پایان اشتراک، لینک‌های عمومی فوراً غیرفعال می‌شوند و مربی ۷ روز برای تمدید فرصت دارد؛ "
          "با تمدید، برنامه‌ها و لینک‌ها دوباره فعال می‌شوند و در غیر این صورت پس از این مهلت برای همیشه حذف می‌شوند و اعتبار برنمی‌گردد.")
FOLDERS = ("receipts", "exports", "branding", "exercises/gifs", "exercises/videos", "exercises/images")


def expired(p: Program, sub_ends_at, now=None) -> bool:
    """برنامه‌ی منقضی: در اشتراک فعال بعد از ۱۰ روز بی‌بازدیدی؛ پس از پایان اشتراک فقط بعد از مهلت ۷ روزه."""
    now = now or utcnow()
    if sub_ends_at is None:
        return now >= plan_links.idle_deadline(p)
    end = as_utc(sub_ends_at)
    if end <= now:
        return now >= end + plan_links.GRACE
    return now >= plan_links.idle_deadline(p)


async def purge_plans(session: AsyncSession, now=None) -> int:
    """Only candidates are queried, so each run stays small as the plan table grows."""
    now = now or utcnow()
    ends = (select(Subscription.coach_id.label("coach_id"), func.max(Subscription.ends_at).label("ends_at"))
            .group_by(Subscription.coach_id).subquery())
    last_activity = func.coalesce(Program.share_active_at, Program.created_at)
    idle_cutoff = now - plan_links.IDLE
    grace_cutoff = now - plan_links.GRACE
    # A regular plan reused by a cycle must stay while that cycle exists; the cycle has its own lifecycle.
    referenced = exists(select(CycleWeek.id).where(
        or_(CycleWeek.program_id == Program.id, CycleWeek.nutrition_program_id == Program.id)))
    rows = (await session.execute(
        select(Program, ends.c.ends_at)
        .outerjoin(ends, ends.c.coach_id == Program.coach_id)
        .where(Program.is_template.is_(False), Program.cycle_id.is_(None), ~referenced, or_(
            and_(or_(ends.c.ends_at.is_(None), ends.c.ends_at > now), last_activity <= idle_cutoff),
            and_(ends.c.ends_at.is_not(None), ends.c.ends_at <= grace_cutoff),
        ))
    )).all()
    n = 0
    for p, sub_ends_at in rows:
        if expired(p, sub_ends_at, now):
            await plan_links.delete_plan(session, p)   # لینک و برنامه با هم؛ اعتبار برنمی‌گردد
            n += 1
    # Training cycles follow the same subscription, idle and renewal-grace lifecycle.
    cycle_activity = func.coalesce(TrainingCycle.share_active_at, TrainingCycle.created_at)
    cycle_rows = (await session.execute(
        select(TrainingCycle, ends.c.ends_at)
        .outerjoin(ends, ends.c.coach_id == TrainingCycle.coach_id)
        .where(or_(
            and_(or_(ends.c.ends_at.is_(None), ends.c.ends_at > now), cycle_activity <= idle_cutoff),
            and_(ends.c.ends_at.is_not(None), ends.c.ends_at <= grace_cutoff),
        ))
    )).all()
    for c, sub_ends_at in cycle_rows:
        if expired(c, sub_ends_at, now):
            await cycle_service.delete_cycle(session, c)
            n += 1
    # Templates stay while the subscription is valid, and are removed only after the renewal grace ends.
    tpl_rows = (await session.execute(
        select(Program).outerjoin(ends, ends.c.coach_id == Program.coach_id)
        .where(Program.is_template.is_(True), Program.cycle_id.is_(None), ends.c.ends_at.is_not(None),
               ends.c.ends_at <= grace_cutoff)
    )).scalars().all()
    for p in tpl_rows:
        await plan_links.delete_plan(session, p)
        n += 1
    return n


async def reconcile_demos(session: AsyncSession, now=None) -> int:
    """Repair old demo rows: an active paid subscription makes the account permanent.

    Earlier admin grants added a non-TRIAL subscription without marking the demo converted,
    so the old demo expiry stayed visible and could affect access. Safe to run repeatedly.
    """
    now = now or utcnow()
    paid = (select(Subscription.id).where(
        Subscription.coach_id == Coach.id, Subscription.plan != Plan.TRIAL,
        Subscription.ends_at > now).exists())
    rows = (await session.execute(
        select(Coach).where(Coach.demo_expires_at.is_not(None), Coach.demo_expires_at > now,
                            Coach.demo_cleaned_at.is_(None), Coach.demo_converted_at.is_(None), paid)
    )).scalars().all()
    for coach in rows:
        await subscription_service.convert_demo(session, coach.id, via="reconcile")
    return len(rows)


async def purge_expired_demos(session: AsyncSession, storage: LocalStorage, now=None) -> list[tuple[int, int]]:
    """پایان دوره‌ی آزمایشی دعوت: حذف کامل داده‌های مالکیت مربی آزمایشی.

    داده‌های مشترک (کتابخانه‌ی مرکزی، رسانه‌های آن)، سایر مربیان، سوابق مالی/حسابرسی و تنظیمات
    دست نمی‌خورند. اجرای دوباره بی‌خطر است (claim شرطی روی demo_cleaned_at).
    """
    now = now or utcnow()
    rows = (await session.execute(
        select(Coach).where(Coach.demo_expires_at.is_not(None), Coach.demo_expires_at <= now,
                            Coach.demo_cleaned_at.is_(None), Coach.demo_converted_at.is_(None))
    )).scalars().all()
    done: list[tuple[int, int]] = []
    files_to_delete: list[str] = []
    for coach in rows:
        # A real subscription (e.g. granted by an admin before conversion was centralised) makes it permanent.
        if (await session.execute(select(Subscription.id).where(
                Subscription.coach_id == coach.id, Subscription.plan != Plan.TRIAL,
                Subscription.ends_at > now).limit(1))).first():
            await subscription_service.convert_demo(session, coach.id, via="cleanup")
            continue
        # Money paid or waiting for review: keep the data (deleting it cannot be undone).
        if (await session.execute(select(Invoice.id).where(
                Invoice.coach_id == coach.id,
                Invoice.status.in_([InvoiceStatus.RECEIPT_SENT, InvoiceStatus.APPROVED])).limit(1))).first():
            continue
        claimed = await session.execute(
            update(Coach).where(Coach.id == coach.id, Coach.demo_cleaned_at.is_(None),
                                Coach.demo_converted_at.is_(None), Coach.demo_expires_at.is_not(None),
                                Coach.demo_expires_at <= now)
            .values(demo_cleaned_at=now).execution_options(synchronize_session=False)
        )
        if claimed.rowcount != 1:
            continue   # هم‌زمان تبدیل/پاک شد
        athlete_ids = list((await session.execute(
            select(CoachAthlete.athlete_id).where(CoachAthlete.coach_id == coach.id))).scalars())
        athlete_user_ids = list((await session.execute(
            select(Athlete.user_id).where(Athlete.id.in_(athlete_ids)))).scalars()) if athlete_ids else []
        program_ids = list((await session.execute(
            select(Program.id).where(Program.coach_id == coach.id))).scalars())
        cycle_ids = select(TrainingCycle.id).where(TrainingCycle.coach_id == coach.id)
        # Weeks point at programs; remove weeks before programs, then remove cycles after programs.
        await session.execute(delete(CycleWeek).where(CycleWeek.cycle_id.in_(cycle_ids)))
        if program_ids or athlete_ids:
            cond = []
            if program_ids:
                cond.append(WorkoutLog.program_id.in_(program_ids))
            if athlete_ids:
                cond.append(WorkoutLog.athlete_id.in_(athlete_ids))
            await session.execute(delete(WorkoutLog).where(or_(*cond)))
        if program_ids:
            plan_ids = select(NutritionPlan.id).where(NutritionPlan.program_id.in_(program_ids))
            meal_ids = select(NutritionMeal.id).where(NutritionMeal.nutrition_id.in_(plan_ids))
            await session.execute(delete(NutritionItem).where(NutritionItem.meal_id.in_(meal_ids)))
            await session.execute(delete(NutritionMeal).where(NutritionMeal.nutrition_id.in_(plan_ids)))
            await session.execute(delete(NutritionPlan).where(NutritionPlan.program_id.in_(program_ids)))
            await session.execute(delete(PlanLinkVisit).where(PlanLinkVisit.program_id.in_(program_ids)))
            await session.execute(delete(ProgramItem).where(ProgramItem.program_id.in_(program_ids)))
            await session.execute(delete(ProgramDay).where(ProgramDay.program_id.in_(program_ids)))
            await session.execute(delete(Program).where(Program.id.in_(program_ids)))
        await session.execute(delete(CyclePhase).where(CyclePhase.cycle_id.in_(cycle_ids)))
        await session.execute(delete(TrainingCycle).where(TrainingCycle.coach_id == coach.id))
        # دعوت‌نامه‌های استفاده‌نشده نباید ورزشکار جدید را به حساب پاک‌شده وصل کنند.
        await session.execute(update(ActivationCode).where(
            ActivationCode.coach_id == coach.id, ActivationCode.status == CodeStatus.ACTIVE)
            .values(status=CodeStatus.REVOKED, revoked_at=now).execution_options(synchronize_session=False))
        await session.execute(delete(CoachAthlete).where(CoachAthlete.coach_id == coach.id))
        if athlete_ids:
            await session.execute(delete(Athlete).where(Athlete.id.in_(athlete_ids)))
        if athlete_user_ids:
            await session.execute(update(User).where(User.id.in_(athlete_user_ids), User.role == Role.ATHLETE)
                                  .values(role=None))
        # فقط حرکات اختصاصیِ همین مربی؛ کتابخانه‌ی مرکزی (coach_id خالی) دست نمی‌خورد.
        if coach.logo_path:
            files_to_delete.append(coach.logo_path)
        own = (await session.execute(select(Exercise).where(Exercise.coach_id == coach.id))).scalars().all()
        for ex in own:
            for rel in (ex.gif_path, ex.video_path, ex.image_path, ex.media_path):
                if rel:
                    files_to_delete.append(rel)
            await session.delete(ex)
        await session.flush()
        done.append((coach.id, coach.user.telegram_id))
    if done:
        # Commit the database changes first: a failed commit must never leave
        # rows pointing at deleted media files.
        await session.commit()
        for rel in files_to_delete:
            storage.delete(rel)
    return done


async def purge_orphans(session: AsyncSession, storage: LocalStorage, now=None) -> int:
    """فایلِ بدون ارجاع در دیتابیس و قدیمی‌تر از ۲۴ ساعت. فایل‌های ارجاع‌شده (کتابخانه، رسید) هرگز حذف نمی‌شوند."""
    now = now or utcnow()
    used: set[str] = set()
    for col in (Invoice.receipt_path, Coach.logo_path, Exercise.gif_path, Exercise.video_path,
                Exercise.image_path, Exercise.media_path):
        used |= {r for (r,) in (await session.execute(select(col).where(col.is_not(None)))).all()}
    n = 0
    for folder in FOLDERS:
        base = storage.root / folder
        for f in base.glob("*") if base.is_dir() else []:
            rel = f"{folder}/{f.name}"
            if f.is_file() and rel not in used and now.timestamp() - f.stat().st_mtime > ORPHAN_AGE.total_seconds():
                storage.delete(rel)
                n += 1
    return n
