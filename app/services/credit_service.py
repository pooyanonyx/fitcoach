"""اعتبار ساخت برنامه: دفتر کل فقط‌افزودنی؛ مانده = جمع ردیف‌ها (انتقال به دوره‌ی بعد خودکار است).

منابع: sub (اشتراک ماهانه/سالانه)، pkg (بسته‌ی خریداری‌شده)، admin (تنظیم ادمین)، plan (مصرف ساخت/ویرایش/واگذاری).
"""
from __future__ import annotations

from sqlalchemy import func, insert, literal, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, CreditEntry
from app.utils.dates import utcnow

PER_SUBSCRIPTION = 15
RULES = (
    "هر اشتراک ماهانه یا سالانه ۱۵ اعتبار دارد و مانده‌ی قبلی با تمدید حفظ می‌شود. "
    "هزینه‌ی ساخت و ویرایش برنامه‌ی عادی و چرخه‌ی تمرینی طبق بخش «هزینه‌های اعتباری» پنل مدیریت "
    "محاسبه می‌شود؛ هزینه‌ی صفر یعنی رایگان. اگر ویرایش لغو، ناموفق یا بدون تغییر باشد اعتباری مصرف نمی‌شود. "
    "حذف یا انقضای برنامه یا چرخه اعتبار را برنمی‌گرداند."
)
_COST_KEYS = {
    "plan_create": "cost_plan_create",
    "plan_edit": "cost_plan_edit",
    "cycle_create": "cost_cycle_create",
    "cycle_edit": "cost_cycle_edit",
    "cycle_copy": "cost_cycle_copy",
}


def _fa_num(value: int) -> str:
    return str(int(value)).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


async def pricing(session: AsyncSession) -> dict[str, int]:
    """Current backend credit prices. The client only displays these; it never sends prices."""
    from app.services import settings_service as cfg
    return {name: int(await cfg.get_value(session, key)) for name, key in _COST_KEYS.items()}


def _cost_text(value: int) -> str:
    return "رایگان" if value <= 0 else f"{_fa_num(value)} اعتبار"


async def rules(session: AsyncSession) -> str:
    p = await pricing(session)
    try:
        from app.services import payment_service as pay
        from app.database.models import Plan
        monthly = await pay.subscription_product(session, Plan.MONTHLY)
        yearly = await pay.subscription_product(session, Plan.YEARLY)
        mc = int(monthly.credits or 0) if monthly is not None else 15
        yc = int(yearly.credits or 0) if yearly is not None else 15
        if mc == yc:
            sub_text = f"هر اشتراک ماهانه یا سالانه {mc} اعتبار دارد"
        else:
            sub_text = f"اشتراک ماهانه {mc} اعتبار و سالانه {yc} اعتبار دارد"
    except Exception:
        sub_text = "هر اشتراک ماهانه یا سالانه ۱۵ اعتبار دارد"
    return (
        f"{sub_text} و مانده‌ی قبلی با تمدید حفظ می‌شود. "
        f"هزینه‌ی ساخت برنامه‌ی عادی {_cost_text(p['plan_create'])} و ویرایش آن {_cost_text(p['plan_edit'])} است. "
        f"ساخت چرخه‌ی تمرینی {_cost_text(p['cycle_create'])}، ویرایش آن {_cost_text(p['cycle_edit'])} و "
        f"ساخت چرخه‌ی جدید از روی چرخه‌ی موجود {_cost_text(p['cycle_copy'])} است. "
        "فازها، هفته‌ها و برنامه‌های داخل چرخه هزینه‌ی جدا ندارند. هزینه‌ی صفر یعنی رایگان. "
        "اگر ویرایش لغو یا ناموفق باشد اعتباری کم نمی‌شود. حذف یا انقضای برنامه اعتبار را برنمی‌گرداند."
    )


async def _forfeited(session: AsyncSession, coach_id: int) -> int:
    """Demo credits still unused when the account became permanent. They expire; used ones stay paid for."""
    coach = await session.get(Coach, coach_id)
    if coach is None or coach.demo_converted_at is None:
        return 0

    async def total(*cond) -> int:
        return int((await session.execute(select(func.coalesce(func.sum(CreditEntry.amount), 0))
                                          .where(CreditEntry.coach_id == coach_id, *cond))).scalar_one())

    granted = await total(CreditEntry.source == "demo")
    used_in_demo = -await total(CreditEntry.source == "plan", CreditEntry.created_at <= coach.demo_converted_at)
    return max(0, granted - used_in_demo)


async def balance(session: AsyncSession, coach_id: int) -> int:
    q = select(func.coalesce(func.sum(CreditEntry.amount), 0)).where(CreditEntry.coach_id == coach_id)
    return int((await session.execute(q)).scalar_one()) - await _forfeited(session, coach_id)


async def balances(session: AsyncSession, coach_ids: list[int]) -> dict[int, int]:
    """Bulk balance for a list of coaches (same rule as balance, few queries)."""
    if not coach_ids:
        return {}
    totals = dict((await session.execute(
        select(CreditEntry.coach_id, func.coalesce(func.sum(CreditEntry.amount), 0))
        .where(CreditEntry.coach_id.in_(coach_ids)).group_by(CreditEntry.coach_id)
    )).all())
    result = {cid: int(totals.get(cid, 0)) for cid in coach_ids}
    converted = dict((await session.execute(
        select(Coach.id, Coach.demo_converted_at)
        .where(Coach.id.in_(coach_ids), Coach.demo_converted_at.is_not(None))
    )).all())
    if not converted:
        return result
    cids = list(converted)
    granted = dict((await session.execute(
        select(CreditEntry.coach_id, func.coalesce(func.sum(CreditEntry.amount), 0))
        .where(CreditEntry.coach_id.in_(cids), CreditEntry.source == "demo")
        .group_by(CreditEntry.coach_id)
    )).all())
    used = dict((await session.execute(
        select(CreditEntry.coach_id, func.coalesce(func.sum(CreditEntry.amount), 0))
        .join(Coach, Coach.id == CreditEntry.coach_id)
        .where(CreditEntry.coach_id.in_(cids), CreditEntry.source == "plan",
               CreditEntry.created_at <= Coach.demo_converted_at)
        .group_by(CreditEntry.coach_id)
    )).all())
    for cid in cids:
        forfeited = max(0, int(granted.get(cid, 0)) - (-int(used.get(cid, 0))))
        result[cid] -= forfeited
    return result


async def breakdown(session: AsyncSession, coach_id: int) -> dict[str, int]:
    q = (select(CreditEntry.source, func.sum(CreditEntry.amount))
         .where(CreditEntry.coach_id == coach_id).group_by(CreditEntry.source))
    rows = dict((await session.execute(q)).all())
    sub = int(rows.get("sub", 0))
    pkg = int(rows.get("pkg", 0))
    admin = int(rows.get("admin", 0))
    demo = int(rows.get("demo", 0)) - await _forfeited(session, coach_id)
    used = int(-rows.get("plan", 0))
    return {"included": sub, "purchased": pkg, "admin": admin, "demo": demo, "used": used,
            "remaining": sub + pkg + admin + demo - used}


async def history(session: AsyncSession, coach_id: int, limit: int = 50) -> list[CreditEntry]:
    return list((await session.execute(
        select(CreditEntry).where(CreditEntry.coach_id == coach_id)
        .order_by(CreditEntry.id.desc()).limit(limit)
    )).scalars().all())


async def summary(session: AsyncSession, coach_id: int) -> str:
    b = await breakdown(session, coach_id)
    return (f"اعتبار ساخت برنامه: {b['remaining']} (از اشتراک: {b['included']}، "
            f"بسته‌ی خریداری‌شده: {b['purchased']}، آزمایشی: {b['demo']}، تنظیم ادمین: {b['admin']}، مصرف‌شده: {b['used']})")


async def add(session: AsyncSession, coach_id: int, amount: int, source: str, ref: str | None = None,
              actor: int | None = None) -> CreditEntry:
    entry = CreditEntry(coach_id=coach_id, amount=amount, source=source, ref=ref, actor_user_id=actor)
    session.add(entry)
    await session.flush()
    return entry


async def consume(session: AsyncSession, coach_id: int, ref: str, amount: int = 1) -> bool:
    """مصرف تعداد مشخص اعتبار با ref یکتا (idempotent).

    amount=0 رایگان است و هیچ ردیفی ثبت نمی‌کند. اگر قبلاً با همین ref مصرف شده باشد
    True برمی‌گردد. مانده برای amount و اعتبار سوخته‌ی دمو با هم بررسی می‌شود.
    """
    amount = int(amount)
    if amount <= 0:
        return True
    existing = (await session.execute(select(CreditEntry.id).where(CreditEntry.ref == ref))).first()
    if existing is not None:
        return True   # این عملیات قبلاً ثبت شده؛ مصرف دوباره انجام نمی‌شود
    await session.execute(select(Coach.id).where(Coach.id == coach_id).with_for_update())
    needed = amount + await _forfeited(session, coach_id)
    have = select(func.coalesce(func.sum(CreditEntry.amount), 0)).where(CreditEntry.coach_id == coach_id)
    try:
        async with session.begin_nested():
            result = await session.execute(insert(CreditEntry).from_select(
                ["coach_id", "amount", "source", "ref", "created_at"],
                select(literal(coach_id), literal(-amount), literal("plan"), literal(ref),
                       literal(utcnow(), CreditEntry.created_at.type)).where(have.scalar_subquery() >= needed)))
            return result.rowcount == 1
    except IntegrityError:
        return True   # درخواست هم‌زمان با همان ref؛ آن یکی ثبت کرده است
