"""Regression tests for the final December 2026 review fixes."""
from datetime import timedelta

import pytest

from app.database.models import Coach, Plan, Referral, Role, User
from app.database.migration_guard import MigrationSafetyError, migration_lock
from app.handlers.coach import subscription as sub_handler
from app.handlers.navigation import _allowed_category
from app.security.authorization import AuthContext
from app.services import credit_service, referral_service as refs, subscription_service as subs
from app.services import wallet_service as wallet
from app.utils.dates import utcnow
from tests.conftest import make_settings


async def _coach_user(session, tg=2002):
    u = User(telegram_id=tg, role=Role.COACH, full_name="C")
    session.add(u)
    await session.flush()
    c = Coach(user_id=u.id)
    session.add(c)
    await session.flush()
    return u, c


def test_main_menu_categories_are_role_limited():
    assert _allowed_category(Role.ADMIN, "users")
    assert not _allowed_category(Role.COACH, "users")
    assert not _allowed_category(None, "pay")
    assert _allowed_category(Role.COACH, "plans")
    assert not _allowed_category(Role.ADMIN, "plans")
    assert not _allowed_category(Role.COACH, "buy")
    assert _allowed_category(None, "buy")
    assert not _allowed_category(Role.ADMIN, "invoices")
    assert _allowed_category(Role.COACH, "support")
    assert _allowed_category(Role.ADMIN, "support")
    assert _allowed_category(Role.COACH, "library")
    assert not _allowed_category(Role.ADMIN, "library")


async def test_expired_demo_is_not_shown_as_active_when_trial_subscription_ends_later(session):
    u, c = await _coach_user(session)
    now = utcnow()
    c.demo_started_at = now - timedelta(days=5)
    c.demo_expires_at = now - timedelta(days=2)
    await subs.grant_days(session, c.id, 30, Plan.TRIAL)
    await session.flush()
    auth = AuthContext(telegram_id=u.telegram_id, user_id=u.id, role=Role.COACH)
    text, _ = await sub_handler._sub_menu_payload(session, auth, make_settings())
    assert "دوره‌ی آزمایشی ۳ روزه به پایان رسیده است" in text
    assert "دوره‌ی آزمایشی ۳ روزه فعال است" not in text


async def test_reversed_referral_cannot_be_used_again(session):
    referrer_u, referrer = await _coach_user(session, 111)
    buyer_u, _ = await _coach_user(session, 222)
    referrer.referral_code = "REFCODE1"
    session.add(Referral(referrer_coach_id=referrer.id, referred_user_id=buyer_u.id,
                         code="REFCODE1", status="REVERSED"))
    await session.flush()
    with pytest.raises(refs.ReferralError):
        await refs.validate_for_purchase(session, buyer_u, "REFCODE1")
    with pytest.raises(refs.ReferralError):
        await refs.preview(session, buyer_u, "REFCODE1")


async def test_bulk_balance_and_subscription_helpers_match_individual_calls(session):
    u1, c1 = await _coach_user(session, 111)
    u2, c2 = await _coach_user(session, 222)
    await wallet.apply(session, c1.id, 500_000, "admin_adjust")
    await wallet.apply(session, c2.id, 120_000, "admin_adjust")
    await credit_service.add(session, c1.id, 5, "demo", f"demo:{c1.id}")
    c1.demo_started_at = utcnow() - timedelta(days=4)
    c1.demo_expires_at = utcnow() - timedelta(days=1)
    await session.flush()
    await credit_service.consume(session, c1.id, "plan:a")
    await subs.grant_days(session, c1.id, 30, Plan.MONTHLY)
    await credit_service.add(session, c2.id, 3, "admin")
    await subs.grant_days(session, c2.id, 10, Plan.MANUAL)
    await session.flush()
    ids = [c1.id, c2.id]
    assert await wallet.balances(session, ids) == {
        c1.id: await wallet.balance(session, c1.id), c2.id: await wallet.balance(session, c2.id),
    }
    assert await credit_service.balances(session, ids) == {
        c1.id: await credit_service.balance(session, c1.id),
        c2.id: await credit_service.balance(session, c2.id),
    }
    assert await subs.active_until_for(session, ids) == {
        c1.id: await subs.active_until(session, c1.id),
        c2.id: await subs.active_until(session, c2.id),
    }


def test_migration_lock_blocks_a_second_migrator():
    url = "sqlite+aiosqlite:///unused-lock-test.db"
    with migration_lock(url):
        with pytest.raises(MigrationSafetyError):
            with migration_lock(url, wait_seconds=0.2):
                pass
    # Released after the first migrator finishes.
    with migration_lock(url, wait_seconds=0.2):
        pass
