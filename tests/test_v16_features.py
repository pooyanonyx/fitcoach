"""آزمون‌های متمرکز v16: کیف پول، کسر/برگشت، بسته‌های اعتبار، معرفی، اطلاعات ورزشکار، کپی/واگذاری، پاک‌سازی."""
import pytest
from sqlalchemy import select

from app.database.models import (
    Athlete, Coach, CoachAthlete, CreditEntry, Exercise, Invoice, InvoiceStatus, Plan, Program, Referral,
    Role, Subscription, User,
)
from app.services import (
    cleanup_service, credit_service, payment_service as pay, plan_links, program_service as ps,
    referral_service as refs, scheduler, subscription_service as subs, wallet_service as wallet,
)
from app.services.storage import LocalStorage
from datetime import timedelta

from app.utils.dates import utcnow
from tests.conftest import make_settings

SETTINGS = make_settings()


async def mk_user(s, tg, role=None, name=None):
    u = User(telegram_id=tg, role=role, full_name=name or f"u{tg}")
    s.add(u)
    await s.flush()
    return u


async def mk_coach(s, tg=2002):
    u = await mk_user(s, tg, Role.COACH)
    c = Coach(user_id=u.id)
    s.add(c)
    await s.flush()
    return u, c


async def mk_ex(s, name="اسکات"):
    ex = Exercise(coach_id=None, name=name, muscle_group="پا")
    s.add(ex)
    await s.flush()
    return ex


async def buy_and_approve(s, coach, admin, plan=Plan.MONTHLY, product_id=None):
    inv = await pay.create_invoice(s, SETTINGS, coach.id, plan, product_id=product_id, use_wallet=False)
    await pay.submit_receipt(s, inv, file_id="f", path=None, file_hash=f"h{inv.id}")
    sub = await pay.approve(s, inv.id, admin.id)
    return inv, sub


# ---------------- wallet ----------------
async def test_wallet_atomic_idempotent_and_non_negative(session):
    _, coach = await mk_coach(session)
    t1 = await wallet.apply(session, coach.id, 100, "admin_adjust", ref="r1", description="a")
    t2 = await wallet.apply(session, coach.id, 100, "admin_adjust", ref="r1", description="a")
    assert t1.id == t2.id and await wallet.balance(session, coach.id) == 100
    t3 = await wallet.apply(session, coach.id, -40, "purchase", ref="r2")
    assert (t3.balance_before, t3.balance_after) == (100, 60)
    with pytest.raises(wallet.WalletError):
        await wallet.apply(session, coach.id, -61, "purchase", ref="r3")
    assert await wallet.balance(session, coach.id) == 60
    rows = await wallet.history(session, coach.id)
    assert [r.ref for r in rows] == ["r2", "r1"]
    with pytest.raises(wallet.WalletError):
        await wallet.apply(session, coach.id, 0, "admin_adjust")
    assert await wallet.total_balances(session) == 60


# ---------------- products / packages ----------------
async def test_default_credit_package_full_wallet_payment_grants_credits(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    _, coach = await mk_coach(session)
    # نسخه‌ی قدیمی از قبل در دیتابیس است؛ باید از فروش خارج شود ولی حذف نشود
    session.add(pay.Product(code="credits_20", kind="credits", title="بسته ۲۰ اعتبار قدیمی",
                            credits=20, price=500_000, active=True, sort=1))
    await session.flush()
    await pay.ensure_default_products(session)
    await pay.ensure_default_products(session)   # idempotent
    products = await pay.list_products(session, kind="credits", active_only=True)
    assert [(p.code, p.credits, p.price) for p in products] == [
        ("credits_5", 5, 100_000), ("credits_10", 10, 150_000), ("credits_15", 15, 180_000)]
    assert all(p.kind == "credits" for p in products)
    legacy = (await session.execute(select(pay.Product).where(pay.Product.code == "credits_20"))).scalar_one()
    assert legacy.active is False   # گزینه‌ی قدیمی حذف نشده، فقط از فروش خارج شده
    p = next(x for x in products if x.code == "credits_10")
    await wallet.apply(session, coach.id, 150_000, "admin_adjust", ref="seed")
    inv = await pay.create_invoice(session, SETTINGS, coach.id, product_id=p.id)
    assert inv.status == InvoiceStatus.APPROVED and inv.amount == 0
    assert (inv.original_amount, inv.wallet_used, inv.credits) == (150_000, 150_000, 10)
    assert await wallet.balance(session, coach.id) == 0
    assert await credit_service.balance(session, coach.id) == 10
    b = await credit_service.breakdown(session, coach.id)
    assert b["purchased"] == 10 and b["remaining"] == 10
    # خرید دوم بدون موجودی: فاکتور در انتظار با مبلغ کامل
    inv2 = await pay.create_invoice(session, SETTINGS, coach.id, product_id=p.id)
    assert inv2.status == InvoiceStatus.PENDING and inv2.amount == 150_000 and inv2.wallet_used == 0
    # پرداخت دستی بسته پس از تأیید هم ۱۰ اعتبار اضافه می‌کند (و پاداش معرفی ندارد)
    await pay.submit_receipt(session, inv2, file_id="f", path=None, file_hash="h2")
    await pay.approve(session, inv2.id, admin.id)
    assert await credit_service.balance(session, coach.id) == 20


async def test_subscription_credits_carry_over_and_reverse_consistently(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    _, coach = await mk_coach(session)
    await credit_service.add(session, coach.id, 2, "admin")
    inv1, sub1 = await buy_and_approve(session, coach, admin, Plan.MONTHLY)
    assert await credit_service.balance(session, coach.id) == 17   # ۲ قبلی + ۱۵
    inv2, sub2 = await buy_and_approve(session, coach, admin, Plan.YEARLY)
    assert await credit_service.balance(session, coach.id) == 32   # مانده حفظ شد + ۱۵
    assert await subs.is_active(session, coach.id)
    await pay.reverse_invoice(session, inv2.id, admin.id, "test")
    assert await credit_service.balance(session, coach.id) == 17
    assert (await session.get(Invoice, inv2.id)).status == InvoiceStatus.REFUNDED
    with pytest.raises(pay.PaymentError):
        await pay.reverse_invoice(session, inv2.id, admin.id)


# ---------------- partial wallet + refunds ----------------
async def test_partial_wallet_payment_refunds_on_reject_cancel_expire_and_reverse(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    _, coach = await mk_coach(session)
    await wallet.apply(session, coach.id, 300_000, "admin_adjust", ref="seed")

    # رد رسید → برگشت سهم کیف پول
    inv = await pay.create_invoice(session, SETTINGS, coach.id, Plan.MONTHLY)
    assert (inv.amount, inv.wallet_used, inv.original_amount) == (700_000, 300_000, 1_000_000)
    assert await wallet.balance(session, coach.id) == 0
    await pay.submit_receipt(session, inv, file_id="f", path=None, file_hash="h1")
    await pay.reject(session, inv.id, admin.id, "بدون واریز")
    assert await wallet.balance(session, coach.id) == 300_000
    with pytest.raises(pay.PaymentError):
        await pay.reject(session, inv.id, admin.id, "دوباره")   # برگشت دوباره انجام نمی‌شود

    # لغو توسط کاربر → برگشت
    inv2 = await pay.create_invoice(session, SETTINGS, coach.id, Plan.MONTHLY)
    await pay.cancel(session, inv2.id, coach_id=coach.id)
    assert (await session.get(Invoice, inv2.id)).status == InvoiceStatus.CANCELLED
    assert await wallet.balance(session, coach.id) == 300_000
    with pytest.raises(pay.PaymentError):
        await pay.cancel(session, inv2.id, coach_id=coach.id)

    # انقضا → برگشت
    inv3 = await pay.create_invoice(session, SETTINGS, coach.id, Plan.MONTHLY)
    inv3.expires_at = utcnow().replace(year=utcnow().year - 1)
    await session.flush()
    expired = await pay.expire_stale(session)
    assert [i.id for i in expired] == [inv3.id]
    assert await wallet.balance(session, coach.id) == 300_000

    # تأیید با پرداخت بخشی، سپس برگشت کل فاکتور: کیف پول + اشتراک + اعتبار
    inv4 = await pay.create_invoice(session, SETTINGS, coach.id, Plan.MONTHLY)
    await pay.submit_receipt(session, inv4, file_id="f", path=None, file_hash="h4")
    await pay.approve(session, inv4.id, admin.id)
    assert await wallet.balance(session, coach.id) == 0 and await subs.is_active(session, coach.id)
    assert await credit_service.balance(session, coach.id) == 15
    await pay.reverse_invoice(session, inv4.id, admin.id, "برگشت")
    assert await wallet.balance(session, coach.id) == 300_000
    assert not await subs.is_active(session, coach.id)
    assert await credit_service.balance(session, coach.id) == 0


# ---------------- referrals ----------------
async def test_referral_tiers_both_sides_reversal_and_guards(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    referee_user, referrer = await mk_coach(session, 2002)
    code = await refs.get_or_create_code(session, referrer)
    other_coach = await mk_coach(session, 2003)
    other_code = await refs.get_or_create_code(session, other_coach[1])
    assert other_code != code
    assert len(code) == 8 and await refs.get_or_create_code(session, referrer) == code
    assert refs.reward_for(1) == 100_000 and refs.reward_for(2) == 150_000
    assert refs.reward_for(3) == 200_000 and refs.reward_for(10) == 200_000
    assert refs.referral_link(code) == f"https://t.me/imfitcoach_bot?start=ref_{code}"

    # خودمعرفی و کد نامعتبر در اعتبارسنجی رد می‌شوند
    with pytest.raises(refs.ReferralError, match="خودتان"):
        await refs.validate_for_purchase(session, referee_user, code)
    with pytest.raises(refs.ReferralError):
        await refs.validate_for_purchase(session, await mk_user(session, 9001), "NOPE1234")
    # واردکردن کد خارج از خرید فقط اعتبارسنجی است و هیچ ردیفی نمی‌سازد
    u_pre = await mk_user(session, 2999)
    pv = await refs.preview(session, u_pre, code.lower())
    assert pv["code"] == code and pv["buyer_reward"] == 100_000
    with pytest.raises(refs.ReferralError, match="هنگام خرید"):
        await refs.apply_code(session, u_pre, code)
    assert await refs.get_for_user(session, u_pre.id) is None

    expected_coach = [100_000, 150_000, 200_000]
    invoices = []
    for i, coach_amount in enumerate(expected_coach):
        u = await mk_user(session, 3000 + i)
        c = await pay.coach_for_purchase(session, u.id)
        # فاکتور با کد معرف ساخته می‌شود؛ تا تأیید، پاداشی نیست
        inv = await pay.create_invoice(session, SETTINGS, c.id, Plan.MONTHLY, use_wallet=False,
                                       referral_code=code.lower())
        assert inv.referral_code == code
        assert await wallet.balance(session, c.id) == 0
        if i == 0:
            assert await wallet.balance(session, referrer.id) == 0
        await pay.submit_receipt(session, inv, file_id="f", path=None, file_hash=f"rh{i}")
        assert await refs.get_for_user(session, u.id) is None   # رسید ارسالی هنوز پاداش ندارد
        await pay.approve(session, inv.id, admin.id)
        invoices.append((inv, c))
        ref = await refs.get_for_user(session, u.id)
        assert ref is not None and ref.status == "REWARDED"
        assert ref.reward_amount == coach_amount and ref.referred_reward == 100_000
        assert await wallet.balance(session, c.id) == 100_000   # خریدار همیشه ثابت ۱۰۰٬۰۰۰
        assert (await session.get(User, u.id)).role == Role.COACH
    assert await wallet.balance(session, referrer.id) == sum(expected_coach)
    assert await refs.qualified_count(session, referrer.id) == 3

    # خرید دوم همان کاربر با همان کد پاداش دوباره نمی‌دهد و کد برای کاربر پاداش‌گرفته رد می‌شود
    c0 = invoices[0][1]
    before = await wallet.balance(session, referrer.id)
    c0wallet = await wallet.balance(session, c0.id)
    u0 = await session.get(User, c0.user_id)
    with pytest.raises(refs.ReferralError, match="قبلاً"):
        await refs.validate_for_purchase(session, u0, code)
    inv_extra = await pay.create_invoice(session, SETTINGS, c0.id, Plan.MONTHLY, use_wallet=False)
    await pay.submit_receipt(session, inv_extra, file_id="f", path=None, file_hash="rx")
    await pay.approve(session, inv_extra.id, admin.id)
    assert await wallet.balance(session, referrer.id) == before
    assert await wallet.balance(session, c0.id) == c0wallet   # خرید بدون کد پاداش معرف ندارد

    # برگشت فاکتور سوم: پاداش هر دو طرف تا سقف موجودی پس گرفته می‌شود
    inv3, c3 = invoices[2]
    c3u = await session.get(User, c3.user_id)
    ref3 = await refs.get_for_user(session, c3u.id)
    await pay.reverse_invoice(session, inv3.id, admin.id, "برگشت")
    assert (await session.get(Referral, ref3.id)).status == "REVERSED"
    assert await wallet.balance(session, c3.id) == 0
    assert await wallet.balance(session, referrer.id) == 450_000 - 200_000
    with pytest.raises(pay.PaymentError):
        await pay.reverse_invoice(session, inv3.id, admin.id)


# ---------------- athlete info / credits / copy / reassign / delete ----------------
async def test_athlete_info_edit_charge_idempotent_cancel_and_copy(session):
    _, coach = await mk_coach(session)
    coach_id = coach.id
    await credit_service.add(session, coach.id, 5, "admin")
    ex = await mk_ex(session)
    p = await ps.create_draft(session, coach.id, None)
    await ps.set_title(session, p, "حجم")
    await ps.add_exercise(session, p, ex)
    # پیش‌نویس تأییدنشده رایگان است
    charged = await ps.update_athlete_info(session, p, name="علی", weight="80", height="180", notes="زانو")
    assert charged is False
    await ps.complete(session, p)
    assert await credit_service.balance(session, coach.id) == 4
    assert (p.athlete_name, p.athlete_weight, p.athlete_height, p.athlete_notes) == ("علی", "80", "180", "زانو")
    assert ps.athlete_display(p) == "علی"

    # هر ویرایش برنامه‌ی ذخیره‌شده ۱ اعتبار؛ با edit_token یکسان فقط یک بار مصرف می‌شود
    tok1 = "e1" * 6
    assert await ps.update_athlete_info(session, p, name="علی", weight="82", height="181", notes="ok",
                                        charge=True, edit_token=tok1) is True
    assert await credit_service.balance(session, coach.id) == 3
    assert await ps.set_title(session, p, "حجم جدید", charge=True, edit_token=tok1) is None
    assert await ps.charge_edit(session, p, tok1) is True   # idempotent برای همان توکن
    assert await credit_service.balance(session, coach.id) == 3
    # ویرایش ناموفق/بدون اعتبار: نه اعتباری کم می‌شود و نه داده‌ای تغییر می‌کند (تراکنش برمی‌گردد)
    await credit_service.add(session, coach.id, -3, "admin")
    assert await credit_service.balance(session, coach.id) == 0
    pid = p.id
    await session.commit()
    with pytest.raises(ps.ProgramError, match="اعتبار"):
        await ps.update_athlete_info(session, p, name="حسن", weight="70", height="170",
                                     charge=True, edit_token="e2" * 6)
    await session.rollback()
    p = await session.get(Program, pid)
    coach = await session.get(Coach, coach_id)
    assert p.athlete_name == "علی" and p.athlete_weight == "82"
    assert await credit_service.balance(session, coach.id) == 0
    # واگذاری (تغییر نام ورزشکار) هم از همین مسیر ۱ اعتبار است
    await credit_service.add(session, coach.id, 2, "admin")
    assert await ps.update_athlete_info(session, p, name="رضا", weight="90", height="185",
                                        charge=True, edit_token="e3" * 6) is True
    assert await credit_service.balance(session, coach.id) == 1

    # کپی: پیش‌نویس تازه تا تأیید اعتبار مصرف نمی‌کند؛ تأیید ۱ اعتبار و اطلاعات ورزشکار کپی می‌شود
    copy = await ps.copy_plan(session, coach.id, p)
    assert copy.confirmed_at is None and copy.athlete_name == "رضا" and copy.athlete_weight == "90"
    assert [it.exercise_name for it in copy.items] == [ex.name]
    assert await credit_service.balance(session, coach.id) == 1
    await ps.complete(session, copy)
    assert await credit_service.balance(session, coach.id) == 0
    # حذف/انقضا اعتبار را برنمی‌گرداند
    await plan_links.delete_plan(session, copy)
    assert await credit_service.balance(session, coach.id) == 0
    assert await session.get(Program, copy.id) is None


async def test_legacy_athlete_plan_reassign_clears_link_and_charges_credit(session):
    _, coach = await mk_coach(session)
    au = await mk_user(session, 55, Role.ATHLETE, "LegacyName")
    ath = Athlete(user_id=au.id)
    session.add(ath)
    await session.flush()
    session.add(CoachAthlete(coach_id=coach.id, athlete_id=ath.id))
    await session.flush()
    await credit_service.add(session, coach.id, 3, "admin")
    ex = await mk_ex(session)
    p = await ps.create_draft(session, coach.id, ath.id)
    await ps.set_title(session, p, "برنامه قدیمی")
    await ps.add_exercise(session, p, ex)
    await ps.complete(session, p)
    assert ps.athlete_display(p, ath) == "LegacyName" and ps.athlete_identity(p) == f"id:{ath.id}"
    assert await ps.update_athlete_info(session, p, name="NewName", weight="75",
                                        charge=True, edit_token="legacy-tok-1") is True
    assert p.athlete_id is None and p.athlete_name == "NewName"
    assert await credit_service.balance(session, coach.id) == 1


async def test_plan_cleanup_and_touch_retention_does_not_restore_credit(session):
    _, coach = await mk_coach(session)
    ex = await mk_ex(session)
    now = utcnow()
    await subs.grant_days(session, coach.id, 30, Plan.MANUAL)
    sub_end = await subs.active_until(session, coach.id)

    async def confirmed(name, created_ago_days, active_ago_days):
        await credit_service.add(session, coach.id, 1, "admin")
        p = await ps.create_draft(session, coach.id, None)
        await ps.set_title(session, p, name)
        await ps.add_exercise(session, p, ex)
        await ps.update_athlete_info(session, p, name="A")
        await ps.complete(session, p)
        p.created_at = now - timedelta(days=created_ago_days)
        p.share_active_at = now - timedelta(days=active_ago_days)
        await session.flush()
        return p

    p_old = await confirmed("قدیمی", 45, 1)           # سقف ۳۰ روزه حذف شد؛ بازدید تازه کافی است
    p_idle = await confirmed("بی‌استفاده", 11, 10)   # ۱۰ روز بی‌استفاده
    p_live = await confirmed("زنده", 10, 8)
    p_old.share_token, p_live.share_token = "o" * 32, "l" * 32
    await session.flush()
    assert not cleanup_service.expired(p_old, sub_end, now)
    assert plan_links.alive(p_old, sub_end, now)
    p_idle.share_token = "x" * 32
    await session.flush()
    plan_links.touch(p_idle)                          # لینک منقضی با بازدید دوباره زنده نمی‌شود
    assert cleanup_service.expired(p_idle, sub_end, now)
    assert not plan_links.alive(p_idle, sub_end, now)
    plan_links.touch(p_live)
    assert not cleanup_service.expired(p_live, sub_end, now)
    assert plan_links.alive(p_live, sub_end, now)
    assert await credit_service.balance(session, coach.id) == 0   # همه اعتبارها مصرف شده
    n = await cleanup_service.purge_plans(session, now)
    assert n == 1
    assert await session.get(Program, p_old.id) is not None
    assert await session.get(Program, p_idle.id) is None
    assert await session.get(Program, p_live.id) is not None
    assert await credit_service.balance(session, coach.id) == 0   # حذف/انقضا اعتبار برنمی‌گرداند


async def test_plan_expiration_follows_subscription_grace_and_renewal(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    _, coach = await mk_coach(session)
    ex = await mk_ex(session)
    now = utcnow()
    await buy_and_approve(session, coach, admin, Plan.MONTHLY)
    end1 = await subs.active_until(session, coach.id)
    await credit_service.add(session, coach.id, 2, "admin")
    p = await ps.create_draft(session, coach.id, None)
    await ps.set_title(session, p, "چرخه") 
    await ps.add_exercise(session, p, ex)
    await ps.complete(session, p)
    p.share_token = "a" * 32
    p.share_active_at = end1 - timedelta(days=1)   # نزدیک پایان اشتراک فعال
    await session.flush()
    assert plan_links.alive(p, end1, now)
    assert plan_links.expires_at(p, end1) == end1
    assert plan_links.retention_until(p, end1, now) == end1 + timedelta(days=7)

    # تمدید زودهنگام: پایان اشتراک جلو می‌رود و عمر برنامه هم با آن جلو می‌رود
    await subs.grant_days(session, coach.id, 30, Plan.MONTHLY)
    end2 = await subs.active_until(session, coach.id)
    assert end2 > end1
    p.share_active_at = end2 - timedelta(days=1)   # بازدید تازه در دوره‌ی تمدیدشده
    await session.flush()
    assert plan_links.alive(p, end2, end1 + timedelta(days=1))
    assert plan_links.retention_until(p, end2, now) == end2 + timedelta(days=7)

    # پایان اشتراک: لینک فوراً غیرفعال، ولی برنامه در مهلت ۷ روزه حذف نمی‌شود
    after_end = end2 + timedelta(seconds=1)
    assert not plan_links.alive(p, end2, after_end)
    assert not cleanup_service.expired(p, end2, after_end)
    assert not cleanup_service.expired(p, end2, end2 + timedelta(days=6, hours=23))
    assert cleanup_service.expired(p, end2, end2 + timedelta(days=7, seconds=1))
    assert await cleanup_service.purge_plans(session, after_end) == 0

    # مربی دومی که اشتراکش ۳ روز پیش تمام شده: لینک مرده، برنامه در مهلت مانده
    _, coach2 = await mk_coach(session, 2003)
    await credit_service.add(session, coach2.id, 1, "admin")
    p2 = await ps.create_draft(session, coach2.id, None)
    await ps.set_title(session, p2, "مهلت")
    await ps.add_exercise(session, p2, ex)
    await ps.complete(session, p2)
    p2.share_token = "b" * 32
    p2.share_active_at = now - timedelta(days=20)
    old_end = now - timedelta(days=3)
    session.add(Subscription(coach_id=coach2.id, plan=Plan.MONTHLY, starts_at=now - timedelta(days=33), ends_at=old_end))
    await session.flush()
    assert not plan_links.alive(p2, old_end, now)
    assert not cleanup_service.expired(p2, old_end, now)
    # تمدید در مهلت: همان لینک و برنامه دوباره فعال و از حذف مصون می‌شوند
    await subs.grant_days(session, coach2.id, 30, Plan.MONTHLY)
    await session.refresh(p2)
    new_end = await subs.active_until(session, coach2.id)
    assert plan_links.alive(p2, new_end, now)
    p2.share_active_at = new_end - timedelta(days=1)
    await session.flush()
    assert plan_links.expires_at(p2, new_end) == new_end
    assert await cleanup_service.purge_plans(session, now) == 0
    assert await session.get(Program, p2.id) is not None


def test_migration_preserves_existing_invoice_and_program_rows(tmp_path, monkeypatch):
    import sqlite3
    from alembic import command
    from alembic.config import Config
    db = tmp_path / "legacy.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db}")
    root = __import__("pathlib").Path(__file__).resolve().parents[1]
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "app" / "database" / "migrations"))
    command.upgrade(cfg, "m5c0e1f28b35")
    c = sqlite3.connect(db)

    def insert_min(table, values):
        cols = c.execute(f"PRAGMA table_info({table})").fetchall()
        row = {}
        for col in cols:
            name, typ, notnull, dflt, pk = col[1], (col[2] or "").upper(), col[3], col[4], col[5]
            if pk:
                continue
            if name in values:
                row[name] = values[name]
            elif dflt is not None:
                continue
            elif notnull:
                if "INT" in typ or "BOOL" in typ:
                    row[name] = 0
                elif "DATE" in typ or "TIME" in typ:
                    row[name] = "2026-01-01 00:00:00"
                else:
                    row[name] = "x"
        keys = ",".join(row)
        marks = ",".join("?" for _ in row)
        cur = c.execute(f"INSERT INTO {table} ({keys}) VALUES ({marks})", tuple(row.values()))
        return cur.lastrowid

    uid = insert_min("users", {"telegram_id": 123, "full_name": "Legacy"})
    cid = insert_min("coaches", {"user_id": uid})
    pid = insert_min("programs", {"coach_id": cid, "title": "Old Plan"})
    iid = insert_min("invoices", {"coach_id": cid, "plan": "MONTHLY", "amount": 90000, "status": "APPROVED",
                                  "expires_at": "2026-01-02 00:00:00"})
    c.commit()
    c.close()
    command.upgrade(cfg, "head")
    c = sqlite3.connect(db)
    assert c.execute("select version_num from alembic_version").fetchone()[0] == "w7f8a9b0c1d2"
    assert c.execute("select title, athlete_name, athlete_weight from programs where id=?", (pid,)).fetchone() == ("Old Plan", None, None)
    inv = c.execute("select amount, status, credits, wallet_used, original_amount from invoices where id=?", (iid,)).fetchone()
    assert inv == (90000, "APPROVED", 0, 0, None)
    tables = {r[0] for r in c.execute("select name from sqlite_master where type='table'")}
    assert {"products", "wallets", "wallet_transactions", "referrals", "discount_codes",
            "discount_redemptions"} <= tables
    cols = {r[1] for r in c.execute("PRAGMA table_info(coaches)")}
    assert "referral_code" in cols
    inv_cols = {r[1] for r in c.execute("PRAGMA table_info(invoices)")}
    assert {"discount_code_id", "discount_amount", "referral_code"} <= inv_cols
    ref_cols = {r[1] for r in c.execute("PRAGMA table_info(referrals)")}
    assert "referred_reward" in ref_cols
    c.close()


async def test_receipt_purge_24h_keeps_pending_and_financial_record(session, tmp_path):
    admin = await mk_user(session, 1001, Role.ADMIN)
    _, coach = await mk_coach(session)
    storage = LocalStorage(tmp_path)

    def make_inv(status, reviewed_ago_hours=None, i=0):
        path = storage.new_path("receipts", "jpg")
        storage.write(path, b"img")
        inv = Invoice(coach_id=coach.id, plan=Plan.MONTHLY, amount=1000, status=status,
                      expires_at=utcnow(), receipt_path=path, receipt_file_id=f"f{i}",
                      receipt_text=f"متن {i}", receipt_hash=f"hash{i}",
                      reviewed_by_user_id=admin.id if status != InvoiceStatus.PENDING else None,
                      reviewed_at=(utcnow() - timedelta(hours=reviewed_ago_hours)
                                   if reviewed_ago_hours is not None else None),
                      original_amount=1000, wallet_used=0, credits=0)
        session.add(inv)
        return inv, path

    pending, p_path = make_inv(InvoiceStatus.PENDING, None, 1)
    approved_old, a_path = make_inv(InvoiceStatus.APPROVED, 25, 2)
    rejected_new, r_path = make_inv(InvoiceStatus.REJECTED, 23, 3)
    approved_new, an_path = make_inv(InvoiceStatus.APPROVED, 1, 4)
    refunded_old, rf_path = make_inv(InvoiceStatus.REFUNDED, 25, 5)
    await session.flush()
    await scheduler.purge_receipts(session, storage, utcnow())
    await session.flush()
    for inv in (pending, rejected_new, approved_new):
        assert inv.receipt_file_id and inv.receipt_text and inv.receipt_path and storage.exists(inv.receipt_path)
    for inv, path in ((approved_old, a_path), (refunded_old, rf_path)):
        assert inv.receipt_file_id is None and inv.receipt_text is None and inv.receipt_path is None
        assert not storage.exists(path)
        assert inv.status in (InvoiceStatus.APPROVED, InvoiceStatus.REFUNDED) and inv.amount == 1000
        assert inv.receipt_hash   # هش برای تشخیص رسید تکراری می‌ماند
