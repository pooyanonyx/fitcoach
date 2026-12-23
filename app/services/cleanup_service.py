"""پاک‌سازی: برنامه‌های منقضی و فایل‌های یتیم. بدون تایمر در حافظه؛ هر اجرا فقط از دیتابیس/دیسک تصمیم می‌گیرد،
بارها اجرا شدنش بی‌خطر است و اجرای جاافتاده در اجرای بعدی جبران می‌شود."""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Athlete, Coach, CoachAthlete, Exercise, Invoice, Program, ProgramDay, ProgramItem,
    InvoiceStatus, Plan, Role, Subscription, User, WorkoutLog,
)
from app.services import plan_links, subscription_service
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, utcnow

log = logging.getLogger(__name__)
ORPHAN_AGE = timedelta(hours=24)   # فایل تازه ممکن است هنوز در حال آپلود/ثبت باشد
NOTICE = "برنامه‌ها موقتی‌اند: حداکثر ۳۰ روز پس از ساخت، یا ۷ روز بدون بازدید مربی یا ورزشکار؛ سپس برای همیشه حذف می‌شوند و اعتبار برنمی‌گردد."
FOLDERS = ("receipts", "exports", "exercises/gifs", "exercises/videos", "exercises/images")


def expired(p: Program, now=None) -> bool:
    """فقط برنامه‌های «موقت» (ساخته‌شده پس از مهاجرت): ۳۰ روز از ساخت، یا ۷ روز بدون فعالیت."""
    now = now or utcnow()
    last = as_utc(p.share_active_at or p.created_at)
    return p.temp and (now >= as_utc(p.created_at) + plan_links.MAX_AGE or now >= last + plan_links.IDLE)


async def purge_plans(session: AsyncSession, now=None) -> int:
    n = 0
    for p in (await session.execute(select(Program).where(Program.temp.is_(True)))).scalars().all():
        if expired(p, now):
            await plan_links.delete_plan(session, p)   # لینک و برنامه با هم؛ اعتبار برنمی‌گردد
            n += 1
    return n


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
        if program_ids or athlete_ids:
            cond = []
            if program_ids:
                cond.append(WorkoutLog.program_id.in_(program_ids))
            if athlete_ids:
                cond.append(WorkoutLog.athlete_id.in_(athlete_ids))
            await session.execute(delete(WorkoutLog).where(or_(*cond)))
        if program_ids:
            await session.execute(delete(ProgramItem).where(ProgramItem.program_id.in_(program_ids)))
            await session.execute(delete(ProgramDay).where(ProgramDay.program_id.in_(program_ids)))
            await session.execute(delete(Program).where(Program.id.in_(program_ids)))
        await session.execute(delete(CoachAthlete).where(CoachAthlete.coach_id == coach.id))
        if athlete_ids:
            await session.execute(delete(Athlete).where(Athlete.id.in_(athlete_ids)))
        if athlete_user_ids:
            await session.execute(update(User).where(User.id.in_(athlete_user_ids), User.role == Role.ATHLETE)
                                  .values(role=None))
        # فقط حرکات اختصاصیِ همین مربی؛ کتابخانه‌ی مرکزی (coach_id خالی) دست نمی‌خورد.
        own = (await session.execute(select(Exercise).where(Exercise.coach_id == coach.id))).scalars().all()
        for ex in own:
            for rel in (ex.gif_path, ex.video_path, ex.image_path, ex.media_path):
                if rel:
                    storage.delete(rel)
            await session.delete(ex)
        await session.flush()
        done.append((coach.id, coach.user.telegram_id))
    return done


async def purge_orphans(session: AsyncSession, storage: LocalStorage, now=None) -> int:
    """فایلِ بدون ارجاع در دیتابیس و قدیمی‌تر از ۲۴ ساعت. فایل‌های ارجاع‌شده (کتابخانه، رسید) هرگز حذف نمی‌شوند."""
    now = now or utcnow()
    used: set[str] = set()
    for col in (Invoice.receipt_path, Exercise.gif_path, Exercise.video_path, Exercise.image_path, Exercise.media_path):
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
