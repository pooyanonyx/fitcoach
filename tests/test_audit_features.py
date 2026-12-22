"""Focused tests for the audit changes: personal codes, demo life cycle, product sync, referral cap."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.bot.keyboards.menus import ADMIN_MENU, menu_for_role
from app.database.models import (
    Athlete, AuditLog, Coach, CoachAthlete, CreditEntry, Exercise, Invoice, Plan, Product, Program,
    Referral, Role, Subscription, User, Wallet, WalletTransaction, WorkoutLog,
)
from app.handlers.navigation import main_menu_kb
from app.services import (
    admin_user_service as aus, cleanup_service, code_service, credit_service, payment_service as pay,
    program_service as ps, referral_service as refs, subscription_service as subs, user_service,
    wallet_service as wallet,
)
from app.services.storage import LocalStorage
from app.utils.dates import as_utc, utcnow
from tests.conftest import make_settings

SETTINGS = make_settings(CARD_NUMBER="6037997000000000", CARD_OWNER="Test", PRICE_MONTHLY=1_000_000,
                         PRICE_YEARLY=2_000_000, PRICE_CREDITS_5=100_000, PRICE_CREDITS_10=150_000,
                         PRICE_CREDITS_15=180_000)


async def _user(s, tg, role=None, name=None):
    u = await user_service.get_or_create_user(s, telegram_id=tg, full_name=name or f"u{tg}", username=None,
                                              admin_ids=frozenset())
    if role:
        u.role = role
    await s.flush()
    return u


async def _coach(s, tg=2002):
    u = await _user(s, tg, Role.COACH)
    c = Coach(user_id=u.id)
    s.add(c)
    await s.flush()
    await refs.get_or_create_code(s, c)
    return u, c


async def test_personal_code_permanent_unique_and_admin_lookup(session):
    a = await _user(session, 5001)
    b = await _user(session, 5002)
    assert a.personal_code and b.personal_code and a.personal_code != b.personal_code
    assert a.personal_code == await user_service.ensure_personal_code(session, a)
    assert await user_service.find_user_by_code(session, a.personal_code.lower()) is a
    _, coach = await _coach(session, 5003)
    code = await refs.get_or_create_code(session, coach)
    assert coach.user.personal_code == code == coach.referral_code
    # code survives expiration / disabling and never changes
    coach.user.is_active = False
    session.add(Subscription(coach_id=coach.id, plan=Plan.TRIAL, starts_at=utcnow() - timedelta(days=5),
                             ends_at=utcnow() - timedelta(days=2)))
    await session.flush()
    assert await user_service.find_user_by_code(session, code) is coach.user
    assert await refs.get_or_create_code(session, coach) == code


async def test_referral_rewards_cap_at_200k_for_all_subsequent_referrals(session):
    admin = await _user(session, 1001, Role.ADMIN)
    _, referrer = await _coach(session, 2002)
    code = await refs.get_or_create_code(session, referrer)
    expected = [100_000, 150_000, 200_000, 200_000, 200_000]
    for i, amount in enumerate(expected):
        u = await _user(session, 6000 + i)
        c = await pay.coach_for_purchase(session, u.id)
        inv = await pay.create_invoice(session, SETTINGS, c.id, Plan.MONTHLY, use_wallet=False,
                                       referral_code=code)
        assert await wallet.balance(session, referrer.id) == sum(expected[:i])
        await pay.submit_receipt(session, inv, file_id="f", path=None, file_hash=f"rh{i}")
        assert await wallet.balance(session, referrer.id) == sum(expected[:i])  # not before approval
        await pay.approve(session, inv.id, admin.id)
        ref = await refs.get_for_user(session, u.id)
        assert (ref.status, ref.reward_amount, ref.referred_reward) == ("REWARDED", amount, 100_000)
        assert await wallet.balance(session, c.id) == 100_000
    assert await wallet.balance(session, referrer.id) == sum(expected)
    assert await refs.qualified_count(session, referrer.id) == 5


async def test_three_day_demo_activation_cleanup_and_safety(session, tmp_path):
    admin = await _user(session, 1001, Role.ADMIN)
    storage = LocalStorage(tmp_path)
    code = await code_service.create_code(session, kind=code_service.CodeKind.COACH_ACTIVATION,
                                          created_by_user_id=admin.id)
    newcomer = await _user(session, 7001)
    before = utcnow()
    role, _ = await code_service.redeem(session, newcomer, code, admin_ids=frozenset({1001}))
    assert role == Role.COACH
    coach = (await session.execute(select(Coach).where(Coach.user_id == newcomer.id))).scalar_one()
    assert coach.demo_started_at is not None
    delta = as_utc(coach.demo_expires_at) - as_utc(coach.demo_started_at)
    assert timedelta(days=2, hours=23) < delta <= timedelta(days=3)
    assert as_utc(coach.demo_expires_at) > before + timedelta(days=2, hours=23)
    assert await subs.is_active(session, coach.id)
    # invitation is one-time; another user cannot use it; duplicate demo blocked
    with pytest.raises(code_service.CodeError):
        await code_service.redeem(session, await _user(session, 7002), code, admin_ids=frozenset({1001}))
    with pytest.raises(code_service.CodeError):
        await code_service.redeem(session, newcomer, code, admin_ids=frozenset({1001}))
    # revoked code rejected
    admin2 = await _user(session, 1002, Role.ADMIN)
    revoked = await code_service.create_code(session, kind=code_service.CodeKind.COACH_ACTIVATION,
                                             created_by_user_id=admin.id)
    row = (await session.execute(select(code_service.ActivationCode).order_by(
        code_service.ActivationCode.id.desc()))).scalars().first()
    await code_service.revoke_code(session, row.id, admin.id)
    with pytest.raises(code_service.CodeError):
        await code_service.redeem(session, await _user(session, 7003), revoked, admin_ids=frozenset({1001}))

    # demo coach creates data + file, an athlete, own exercise, and another coach has data
    await credit_service.add(session, coach.id, 3, "admin")
    central = Exercise(coach_id=None, name="مرکزی", muscle_group="پا")
    own_ex = Exercise(coach_id=coach.id, name="اختصاصی", muscle_group="پا", gif_path="exercises/gifs/x.gif")
    storage.write("exercises/gifs/x.gif", b"gif")
    session.add_all([central, own_ex])
    await session.flush()
    au = await _user(session, 7101, Role.ATHLETE)
    ath = Athlete(user_id=au.id)
    session.add(ath)
    await session.flush()
    session.add(CoachAthlete(coach_id=coach.id, athlete_id=ath.id))
    p = await ps.create_draft(session, coach.id, None)
    await ps.set_title(session, p, "برنامه آزمایشی")
    await ps.add_exercise(session, p, central)
    await ps.complete(session, p)
    session.add(WorkoutLog(athlete_id=ath.id, program_id=p.id, day_title="جلسه"))
    inv = Invoice(coach_id=coach.id, plan=Plan.MONTHLY, amount=1000, expires_at=utcnow())
    session.add(inv)
    await wallet.apply(session, coach.id, 500, "admin_adjust", description="seed")
    other_u, other_c = await _coach(session, 7202)
    other_p = await ps.create_draft(session, other_c.id, None)
    await ps.set_title(session, other_p, "دیگری")
    await ps.add_exercise(session, other_p, central)
    await session.flush()

    # before expiry: nothing deleted
    assert await cleanup_service.purge_expired_demos(session, storage, utcnow()) == []
    assert await session.get(Program, p.id) is not None

    # expire by 3 days
    later = as_utc(coach.demo_expires_at) + timedelta(seconds=1)
    done = await cleanup_service.purge_expired_demos(session, storage, later)
    assert done == [(coach.id, newcomer.telegram_id)]
    assert await session.get(Program, p.id) is None
    assert await session.get(Exercise, own_ex.id) is None
    assert await session.get(Exercise, central.id) is not None and not storage.exists("exercises/gifs/x.gif")
    assert (await session.execute(select(CoachAthlete).where(CoachAthlete.coach_id == coach.id))).first() is None
    assert (await session.execute(select(Athlete).where(Athlete.id == ath.id))).first() is None
    assert (await session.execute(select(WorkoutLog).where(WorkoutLog.program_id == p.id))).first() is None
    assert (await session.get(User, au.id)).role is None   # athlete account kept but no role
    assert await session.get(Program, other_p.id) is not None   # other coach untouched
    assert await session.get(Coach, other_c.id) is not None
    assert await session.get(Invoice, inv.id) is not None   # financial records kept
    assert await wallet.balance(session, coach.id) == 500
    end = await subs.active_until(session, coach.id)
    assert end is not None and as_utc(end) <= later   # demo access has ended at its expiry time
    # idempotent second run
    assert await cleanup_service.purge_expired_demos(session, storage, later + timedelta(days=1)) == []
    assert await session.get(Program, other_p.id) is not None


async def test_demo_converts_on_subscription_and_cleanup_cannot_delete_paid_data(session, tmp_path):
    admin = await _user(session, 1001, Role.ADMIN)
    storage = LocalStorage(tmp_path)
    code = await code_service.create_code(session, kind=code_service.CodeKind.COACH_ACTIVATION,
                                          created_by_user_id=admin.id)
    newcomer = await _user(session, 7301)
    await code_service.redeem(session, newcomer, code, admin_ids=frozenset({1001}))
    coach = (await session.execute(select(Coach).where(Coach.user_id == newcomer.id))).scalar_one()
    await credit_service.add(session, coach.id, 2, "admin")
    ex = Exercise(coach_id=None, name="مرکزی", muscle_group="پا")
    session.add(ex)
    await session.flush()
    p = await ps.create_draft(session, coach.id, None)
    await ps.set_title(session, p, "حفظ‌شده")
    await ps.add_exercise(session, p, ex)
    await ps.complete(session, p)
    old_expiry = as_utc(coach.demo_expires_at)
    # rejected/pending purchase must NOT convert
    inv_bad = await pay.create_invoice(session, SETTINGS, coach.id, Plan.MONTHLY, use_wallet=False)
    await pay.submit_receipt(session, inv_bad, file_id="f", path=None, file_hash="bad")
    await pay.reject(session, inv_bad.id, admin.id, "test")
    await session.refresh(coach)
    assert coach.demo_expires_at is not None and coach.demo_converted_at is None
    # approved purchase converts
    inv = await pay.create_invoice(session, SETTINGS, coach.id, Plan.MONTHLY, use_wallet=False)
    await pay.submit_receipt(session, inv, file_id="f", path=None, file_hash="good")
    sub = await pay.approve(session, inv.id, admin.id)
    assert sub is not None
    await session.refresh(coach)
    assert coach.demo_converted_at is not None and coach.demo_expires_at is None
    later = old_expiry + timedelta(days=1)
    assert await cleanup_service.purge_expired_demos(session, storage, later) == []
    assert await session.get(Program, p.id) is not None
    assert await subs.is_active(session, coach.id)


async def test_product_source_of_truth_and_no_deactivation_of_new_products(session):
    admin = await _user(session, 1001, Role.ADMIN)
    _, coach = await _coach(session, 2002)
    await pay.ensure_default_products(session, SETTINGS)
    # product created from Mini App (service layer is shared)
    p = await pay.create_product(session, title="بسته ویژه ۷ اعتبار", credits=7, price=123_000)
    await pay.ensure_default_products(session, SETTINGS)   # must not disable admin-created product
    all_products = await pay.list_products(session, active_only=False)
    assert any(x.id == p.id and x.active for x in all_products)
    assert any(x.code == "sub_monthly" and x.kind == "subscription" for x in all_products)
    # bot edit reflected in Mini App shop / quote
    await pay.update_product(session, p, title="بسته ویرایش‌شده", price=111_000, credits=9)
    active = await pay.list_products(session, kind="credits", active_only=True)
    assert next(x for x in active if x.id == p.id).title == "بسته ویرایش‌شده"
    q = await pay.quote(session, SETTINGS, coach.id, product_id=p.id)
    assert (q["price"], q["credits"]) == (111_000, 9)
    # subscription price edited through product is used by plan checkout
    sub_p = await pay.subscription_product(session, Plan.MONTHLY)
    await pay.update_product(session, sub_p, price=1_234_000)
    q2 = await pay.quote(session, SETTINGS, coach.id, Plan.MONTHLY)
    assert q2["price"] == 1_234_000
    from app.services import settings_service as cfg
    assert await cfg.get_value(session, SETTINGS, "price_monthly") == 1_234_000
    # editing the old setting also updates the product
    await cfg.set_value(session, "price_yearly", 2_500_000)
    assert (await pay.subscription_product(session, Plan.YEARLY)).price == 2_500_000
    # product created via Mini App shop route? ensure price/active filter works
    await pay.update_product(session, p, active=False)
    assert p.id not in [x.id for x in await pay.list_products(session, kind="credits", active_only=True)]


async def test_admin_user_management_by_code(session):
    admin = await _user(session, 1001, Role.ADMIN)
    target = await _user(session, 8101, Role.COACH, "Target Coach")
    coach = Coach(user_id=target.id)
    session.add(coach)
    await session.flush()
    code = await user_service.ensure_personal_code(session, target)
    found = await user_service.find_user_by_code(session, code)
    assert found is target
    await aus.apply_action(session, found, {"type": "days", "value": 30}, actor_user_id=admin.id,
                           actor_telegram_id=admin.telegram_id)
    assert await subs.is_active(session, coach.id)
    await aus.apply_action(session, found, {"type": "plan", "plan": "YEARLY"}, actor_user_id=admin.id,
                           actor_telegram_id=admin.telegram_id)
    o = await aus.overview(session, target)
    assert o["subscription_plan"] == "YEARLY"
    await aus.apply_action(session, found, {"type": "reduce_days", "value": 5}, actor_user_id=admin.id,
                           actor_telegram_id=admin.telegram_id)
    with pytest.raises(aus.AdminUserError):
        await aus.apply_action(session, found, {"type": "wallet", "value": 5000, "reason": ""},
                               actor_user_id=admin.id, actor_telegram_id=admin.telegram_id)
    await aus.apply_action(session, found, {"type": "wallet", "value": 5000, "reason": "هدیه"},
                           actor_user_id=admin.id, actor_telegram_id=admin.telegram_id)
    await aus.apply_action(session, found, {"type": "credits", "value": 3}, actor_user_id=admin.id,
                           actor_telegram_id=admin.telegram_id)
    await aus.apply_action(session, found, {"type": "active", "value": 0}, actor_user_id=admin.id,
                           actor_telegram_id=admin.telegram_id)
    assert target.is_active is False
    o = await aus.overview(session, target)
    assert o["wallet"] == 5000 and o["credits"]["remaining"] == 3 and o["active"] is False
    assert await user_service.find_user_by_code(session, code) is target   # code unchanged after disable
    assert await session.get(Coach, coach.id) is not None
    assert (await session.execute(select(AuditLog).where(AuditLog.action == "admin_user.wallet"))).first()


def test_role_main_menus_are_role_specific_and_inline():
    admin_kb = main_menu_kb(Role.ADMIN)
    coach_kb = main_menu_kb(Role.COACH)
    visitor_kb = main_menu_kb(None)
    assert len(admin_kb.inline_keyboard) * 2 >= len(ADMIN_MENU)
    assert all(len(r) <= 2 for r in admin_kb.inline_keyboard)
    assert all(btn.callback_data.startswith("nv:c:") for r in coach_kb.inline_keyboard for btn in r)
    assert all(btn.callback_data.startswith("nv:c:") for r in visitor_kb.inline_keyboard for btn in r)
    assert any(btn.callback_data == "nv:c:users" for r in admin_kb.inline_keyboard for btn in r)
    assert not any(btn.callback_data == "nv:c:users" for r in coach_kb.inline_keyboard for btn in r)
    assert isinstance(menu_for_role(Role.ADMIN), object)
