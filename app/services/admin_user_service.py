"""مدیریت کاربران توسط ادمین بر اساس کد شخصی: نمای کلی حساب و اقدامات مالی/اشتراک.

همه‌ی تغییرها سرورساید، در دفتر کل و گزارش عملیات ثبت می‌شوند و هیچ داده‌ای حذف نمی‌شود.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, Invoice, Plan, Role, Subscription, User
from app.security.audit import record_audit
from app.services import activity_service, credit_service, payment_service as pay, subscription_service as subs
from app.services import user_service, wallet_service as wallet
from app.utils.dates import as_utc, fmt_date, utcnow


class AdminUserError(Exception):
    pass


async def coach_of(session: AsyncSession, user: User) -> Coach | None:
    return (await session.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()


async def overview(session: AsyncSession, user: User) -> dict:
    code = await user_service.ensure_personal_code(session, user)
    coach = await coach_of(session, user)
    role = {Role.COACH: "coach", Role.ATHLETE: "athlete", Role.ADMIN: "admin", None: "visitor"}[user.role]
    data = {
        "user_id": user.id, "telegram_id": user.telegram_id, "name": user.full_name or "",
        "username": user.username or "", "role": role, "role_label": {
            "coach": "مربی", "athlete": "ورزشکار", "admin": "مدیر", "visitor": "فعال‌نشده"}[role],
        "personal_code": code, "active": user.is_active, "created": fmt_date(user.created_at, True),
        "coach_id": coach.id if coach else None,
        "subscription": None, "subscription_plan": None, "subscription_active": False,
        "subscription_days_left": 0, "demo_active": False, "demo_expires_at": None, "demo_days_left": 0,
        "demo_expired": False, "credits": {"remaining": 0, "included": 0, "purchased": 0, "admin": 0, "used": 0},
        "wallet": 0, "invoices": [], "wallet_transactions": [], "credit_history": [], "subscriptions": [],
        "activity": [],
    }
    if coach is None:
        return data
    end = await subs.active_until(session, coach.id)
    now = utcnow()
    active = bool(end and end > now)
    days_left = max(0, (as_utc(end) - now).days) if active else 0
    demo_exp = coach.demo_expires_at
    demo_active = bool(demo_exp and as_utc(demo_exp) > now and coach.demo_converted_at is None)
    data |= {
        "subscription": fmt_date(end, True) if end else None,
        "subscription_plan": (await session.execute(
            select(Subscription.plan).where(Subscription.coach_id == coach.id).order_by(Subscription.id.desc())
        )).scalars().first().value if end else None,
        "subscription_active": active, "subscription_days_left": days_left,
        "demo_active": demo_active,
        "demo_expires_at": fmt_date(demo_exp, True) if demo_exp else None,
        "demo_days_left": max(0, (as_utc(demo_exp) - now).days) if demo_active else 0,
        "demo_cleaned": coach.demo_cleaned_at is not None,
        "demo_expired": bool(coach.demo_converted_at is None and coach.demo_started_at is not None and
                             (coach.demo_cleaned_at is not None or coach.demo_expires_at is None
                              or as_utc(coach.demo_expires_at) <= now)),
        "demo_converted": coach.demo_converted_at is not None,
        "credits": await credit_service.breakdown(session, coach.id),
        "wallet": await wallet.balance(session, coach.id),
        "wallet_transactions": [{
            "id": t.id, "amount": t.amount, "before": t.balance_before, "after": t.balance_after,
            "kind": t.kind, "description": t.description, "created": fmt_date(t.created_at, True),
        } for t in await wallet.history(session, coach.id, 30)],
        "credit_history": [{
            "id": e.id, "amount": e.amount, "source": e.source, "created": fmt_date(e.created_at, True),
        } for e in await credit_service.history(session, coach.id, 30)],
        "subscriptions": [{
            "id": s.id, "plan": s.plan.value, "starts": fmt_date(s.starts_at, True),
            "ends": fmt_date(s.ends_at, True), "invoice_id": s.invoice_id,
        } for s in (await session.execute(
            select(Subscription).where(Subscription.coach_id == coach.id).order_by(Subscription.id.desc()).limit(20)
        )).scalars()],
        "invoices": [{
            "id": i.id, "plan": i.plan.value, "amount": i.amount, "status": i.status.value,
            "created": fmt_date(i.created_at, True),
        } for i in (await session.execute(
            select(Invoice).where(Invoice.coach_id == coach.id).order_by(Invoice.id.desc()).limit(30)
        )).scalars()],
        "activity": [{
            "id": e.id, "type": e.event_type, "entity_type": e.entity_type, "entity_id": e.entity_id,
            "summary": e.summary, "old": e.old_value, "new": e.new_value, "created": fmt_date(e.created_at, True),
        } for e in await activity_service.list_for_coach(session, coach.id, limit=30)],
    }
    return data


async def _ensure_coach(session: AsyncSession, user: User) -> Coach:
    if user.role == Role.ATHLETE:
        raise AdminUserError("این حساب ورزشکار است؛ برای عملیات مربی‌گری قابل تغییر نیست.")
    coach = await coach_of(session, user)
    if coach is None:
        coach = Coach(user_id=user.id)
        session.add(coach)
        await session.flush()
    if user.role is None:
        user.role = Role.COACH
    await user_service.ensure_personal_code(session, user)
    if not coach.referral_code:
        coach.referral_code = user.personal_code
    await session.flush()
    return coach


async def apply_action(session: AsyncSession, user: User, body: dict, *, actor_user_id: int,
                       actor_telegram_id: int | None) -> dict:
    """اجرای اقدام ادمین. body: type و value/reason/plan."""
    kind = str(body.get("type") or "")
    reason = " ".join(str(body.get("reason") or "").split())[:200]
    try:
        value = int(body.get("value") or 0)
    except (TypeError, ValueError):
        raise AdminUserError("مقدار نامعتبر است.")
    target_coach = await coach_of(session, user)
    details: dict = {"user_id": user.id}
    if kind in ("days", "credits", "plan"):
        coach = await _ensure_coach(session, user)
        target_coach = coach
        details["coach_id"] = coach.id
    if kind == "days":
        plan = Plan.MANUAL
        raw_plan = str(body.get("plan") or "").upper()
        if raw_plan in ("MONTHLY", "YEARLY"):
            plan = Plan(raw_plan)
        if value > 0:
            await subs.grant_days(session, target_coach.id, min(value, 3650), plan)
        elif value < 0:
            await subs.reduce_time(session, target_coach.id, min(-value, 3650))
        else:
            await subs.reduce_time(session, target_coach.id, None)
        details |= {"value": value, "plan": plan.value}
    elif kind == "reduce_days":
        if target_coach is None:
            raise AdminUserError("این کاربر اشتراک ندارد.")
        await subs.reduce_time(session, target_coach.id, None if value <= 0 else min(value, 3650))
        details |= {"days": value}
    elif kind == "plan":
        if target_coach is None:
            raise AdminUserError("این کاربر اشتراک ندارد.")
        raw_plan = str(body.get("plan") or "").upper()
        if raw_plan not in ("MONTHLY", "YEARLY"):
            raise AdminUserError("نوع اشتراک را ماهانه یا سالانه انتخاب کنید.")
        changed = await subs.set_plan_type(session, target_coach.id, Plan(raw_plan))
        if not changed:
            raise AdminUserError("اشتراک فعالی برای تغییر نوع وجود ندارد.")
        details |= {"plan": raw_plan}
    elif kind == "credits":
        if value == 0:
            raise AdminUserError("تعداد اعتبار نامعتبر است.")
        have = await credit_service.balance(session, target_coach.id)
        value = max(-have, min(value, 1000))
        if value == 0:
            raise AdminUserError("اعتبار قابل کاهش وجود ندارد.")
        await credit_service.add(session, target_coach.id, value, "admin", actor=actor_user_id)
        details |= {"value": value}
    elif kind == "wallet":
        if len(reason) < 2:
            raise AdminUserError("دلیل تنظیم دستی کیف پول را بنویسید.")
        if value == 0:
            raise AdminUserError("مبلغ نامعتبر است.")
        if target_coach is None:
            raise AdminUserError("این کاربر کیف پول ندارد.")
        try:
            await wallet.apply(session, target_coach.id, value, "admin_adjust", description=reason,
                               actor_user_id=actor_user_id)
        except wallet.WalletError as exc:
            raise AdminUserError(str(exc))
        details |= {"value": value, "reason": reason}
    elif kind in ("toggle", "active", "block"):
        if kind == "toggle":
            new_active = not user.is_active
        elif kind == "active":
            new_active = bool(value)
        else:   # block: value=1 یعنی مسدود
            new_active = not bool(value)
        user.is_active = new_active
        details |= {"is_active": new_active}
        if kind == "block":
            details["blocked"] = not new_active
    else:
        raise AdminUserError("عملیات نامعتبر است.")
    if reason and kind != "wallet":
        details["reason"] = reason
    await activity_service.record(session, actor_user_id=actor_user_id,
                                 target_coach_id=(target_coach.id if target_coach is not None else None),
                                 event_type=f"admin_user.{kind}", entity_type="user", entity_id=str(user.id),
                                 summary=f"عملیات {kind} روی کاربر {user.id}", new_value=details)
    await record_audit(session, action=f"admin_user.{kind}", actor_user_id=actor_user_id,
                       actor_telegram_id=actor_telegram_id, target_type="user", target_id=user.id,
                       details=details)
    await session.flush()
    return details
