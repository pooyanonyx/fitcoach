"""Regression tests for the December 2026 backend/database audit fixes.

Each test covers a specific defect found during the audit:
- inconsistent remaining-days calculation between bot, Mini App and admin
- wrong reward shown to the referred buyer (referrer tier instead of buyer reward)
- saved (persistent) referral code not really removable in bot checkout
- no-op plan edit charging a credit
- non-object session/item payload causing HTTP 500 instead of 400
- stale active referral code reported as active
- export quota blocked for the whole day after a crashed export
- capped wallet debit failing under concurrent spending
"""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.database.models import (
    Coach, ExportQuota, Invoice, InvoiceStatus, Plan, Role, Subscription, User,
)
from app.services import (
    export_quota_service as eqs, payment_service as pay, referral_service as refs,
    subscription_service as subs, wallet_service as wallet,
)
from app.utils.dates import utcnow
from tests.conftest import ADMIN_TG_ID, COACH_TG_ID
from tests.test_webapp_api import SETTINGS, auth, client, seed_coach  # noqa: F401


def _tg_auth(tg_id: int):
    return auth(tg_id)


# ---------------- consistent remaining days ----------------
async def test_days_left_rounds_partial_days_up_and_matches_snapshot(session):
    now = utcnow()
    assert subs.days_left(now + timedelta(days=30)) == 30
    assert subs.days_left(now + timedelta(days=29, seconds=1)) == 30
    assert subs.days_left(now + timedelta(hours=1)) == 1
    assert subs.days_left(now - timedelta(seconds=1)) == 0
    assert subs.days_left(None) == 0

    user = User(telegram_id=8801, role=Role.COACH, full_name="C")
    session.add(user)
    await session.flush()
    coach = Coach(user_id=user.id)
    session.add(coach)
    await session.flush()
    await subs.grant_days(session, coach.id, 30, Plan.MANUAL)
    snap = await subs.status_snapshot(session, coach)
    assert snap["active"] is True
    assert snap["days_left"] == 30
    assert snap["plan"] == "MANUAL"
    assert snap["demo_active"] is False


async def test_api_me_subscription_days_are_consistent_with_service(client, session_factory):
    await seed_coach(session_factory)
    r = await client.get("/api/me", headers=auth(COACH_TG_ID, first_name="Coach"))
    assert r.status == 200
    me = await r.json()
    assert me["subscriptionActive"] is True
    assert me["subscriptionDaysLeft"] == 30
    assert me["subscriptionPlan"] == "MANUAL"


async def test_api_me_demo_days_are_full_three_days(client, session_factory):
    async with session_factory() as s:
        u = User(telegram_id=6001, role=Role.COACH, full_name="Demo")
        s.add(u)
        await s.flush()
        c = Coach(user_id=u.id, demo_started_at=utcnow(), demo_expires_at=utcnow() + timedelta(days=3))
        s.add(c)
        await s.flush()
        await subs.grant_days(s, c.id, 3, Plan.TRIAL)
        await s.commit()
    me = await (await client.get("/api/me", headers=auth(6001, first_name="Demo"))).json()
    assert me["demoActive"] is True
    assert me["demoDaysLeft"] == 3
    assert me["subscriptionActive"] is True
    assert me["subscriptionDaysLeft"] == 3


# ---------------- referral correctness ----------------
async def _buyer(session_factory, tg_id: int):
    async with session_factory() as s:
        u = User(telegram_id=tg_id, role=Role.COACH, full_name=f"B{tg_id}")
        s.add(u)
        await s.flush()
        c = Coach(user_id=u.id)
        s.add(c)
        await s.commit()
        return c.id


async def test_buyer_sees_buyer_reward_not_referrer_tier(client, session_factory):
    await seed_coach(session_factory)
    async with session_factory() as s:
        coach = (await s.execute(select(Coach).where(Coach.user_id == (await s.execute(
            select(User.id).where(User.telegram_id == COACH_TG_ID))).scalar_one()))).scalar_one()
        code = await refs.get_or_create_code(s, coach)
        await s.commit()
    admin = auth(ADMIN_TG_ID, first_name="Admin")
    for i, tg in enumerate((7001, 7002), 1):
        await _buyer(session_factory, tg)
        headers = auth(tg, first_name=f"B{tg}")
        r = await client.post("/api/invoices", headers=headers,
                              json={"plan": "MONTHLY", "referral_code": code, "use_wallet": False})
        assert r.status == 200, await r.text()
        iid = (await r.json())["id"]
        r = await client.post(f"/api/invoices/{iid}/receipt", headers=headers, data={"text": "receipt text"})
        assert r.status == 200, await r.text()
        r = await client.post(f"/api/admin/payments/{iid}/approve", headers=admin)
        assert r.status == 200, await r.text()
    # Second referral earns the referrer 150,000 (tier 2), but the buyer always gets 100,000.
    async with session_factory() as s:
        rows = (await s.execute(select(refs.Referral).order_by(refs.Referral.id))).scalars().all()
        assert [r.reward_amount for r in rows] == [100_000, 150_000]
        assert [r.referred_reward for r in rows] == [100_000, 100_000]
    st = await (await client.get("/api/referral/status", headers=auth(7002, first_name="B7002"))).json()
    assert st["status"] == "REWARDED" and st["reward"] == 100_000
    # A still-unactivated referred user also sees the buyer reward in /api/me.
    async with session_factory() as s:
        visitor = User(telegram_id=7003, full_name="V")
        s.add(visitor)
        await s.flush()
        s.add(refs.Referral(referrer_coach_id=coach.id, referred_user_id=visitor.id, code=code,
                            status="REWARDED", reward_amount=150_000, referred_reward=100_000))
        await s.commit()
    me = await (await client.get("/api/me", headers=auth(7003, first_name="V"))).json()
    assert me["role"] == "visitor" and me["referral"]["reward"] == 100_000


async def test_saved_referral_can_be_skipped_for_one_purchase(session):
    run = User(telegram_id=7100, role=Role.COACH, full_name="R")
    other = User(telegram_id=7101, role=Role.COACH, full_name="O")
    session.add_all([run, other])
    await session.flush()
    rc, oc = Coach(user_id=run.id), Coach(user_id=other.id)
    session.add_all([rc, oc])
    await session.flush()
    code = await refs.get_or_create_code(session, rc)
    buyer_user = User(telegram_id=7102, role=Role.COACH, full_name="B")
    session.add(buyer_user)
    await session.flush()
    buyer = Coach(user_id=buyer_user.id)
    session.add(buyer)
    await session.flush()
    await refs.save_active_code(session, buyer_user, code)

    q_skip = await pay.quote(session, SETTINGS, buyer.id, Plan.MONTHLY,
                             use_wallet=False, use_saved_referral=False)
    assert q_skip["referral"] is None and q_skip["referral_code"] is None
    q_auto = await pay.quote(session, SETTINGS, buyer.id, Plan.MONTHLY, use_wallet=False)
    assert q_auto["referral_code"] == code
    inv = await pay.create_invoice(session, SETTINGS, buyer.id, Plan.MONTHLY,
                                   use_wallet=False, use_saved_referral=False)
    assert inv.referral_code is None
    # The saved code is still stored for future purchases.
    assert buyer_user.active_referral_code == code


async def test_invalid_saved_referral_code_is_not_reported_active(client, session_factory):
    async with session_factory() as s:
        u = User(telegram_id=6002, role=Role.COACH, full_name="Stale", active_referral_code="GHOST123")
        s.add(u)
        await s.flush()
        s.add(Coach(user_id=u.id))
        await s.commit()
    me = await (await client.get("/api/me", headers=auth(6002, first_name="Stale"))).json()
    assert me["activeReferralCode"] is None


# ---------------- plan editing ----------------
async def test_noop_plan_edit_does_not_charge_credit(client, session_factory):
    _, ex = await seed_coach(session_factory)
    p = await (await client.post("/api/plans", headers=auth(COACH_TG_ID, first_name="Coach"),
                                 json={"title": "P1", "sessions": [{"items": [{"id": ex, "sets": "3"}]}]})).json()
    async def credits():
        return (await (await client.get("/api/wallet", headers=auth(COACH_TG_ID, first_name="Coach"))).json())[
            "credits"]["remaining"]
    assert await credits() == 2
    url = f"/api/plans/{p['id']}"
    # Same title and no other change: nothing is charged.
    r = await client.put(url, headers=auth(COACH_TG_ID, first_name="Coach"),
                         json={"edit_id": "noop-1", "title": "P1"})
    assert r.status == 200 and await credits() == 2
    # An actual change still costs one credit.
    r = await client.put(url, headers=auth(COACH_TG_ID, first_name="Coach"),
                         json={"edit_id": "real-1", "title": "P2"})
    assert r.status == 200 and await credits() == 1


async def test_malformed_session_payload_returns_400_not_500(client, session_factory):
    await seed_coach(session_factory)
    headers = auth(COACH_TG_ID, first_name="Coach")
    for sessions in ([{"items": [123]}], [{"items": [{"id": "abc"}]}], ["bad"]):
        r = await client.post("/api/plans", headers=headers, json={"title": "Bad", "sessions": sessions})
        assert r.status == 400, (r.status, await r.text())


# ---------------- background jobs / quotas ----------------
async def test_crashed_export_pending_quota_is_reclaimed_after_timeout(session):
    u = User(telegram_id=7200, role=Role.COACH, full_name="C")
    session.add(u)
    await session.flush()
    c = Coach(user_id=u.id)
    session.add(c)
    await session.flush()
    first = await eqs.reserve(session, c.id, "pdf")
    with pytest.raises(eqs.ExportQuotaError):
        await eqs.reserve(session, c.id, "xlsx")   # fresh pending blocks
    first.created_at = utcnow() - timedelta(minutes=11)
    await session.flush()
    again = await eqs.reserve(session, c.id, "xlsx")   # stale pending is reclaimed
    assert again.id == first.id and again.kind == "xlsx" and again.status == "pending"
    await eqs.complete(session, again)
    with pytest.raises(eqs.ExportQuotaError):
        await eqs.reserve(session, c.id, "pdf")


async def test_capped_debit_retries_when_balance_changes_concurrently(session, monkeypatch):
    u = User(telegram_id=7300, role=Role.COACH, full_name="C")
    session.add(u)
    await session.flush()
    c = Coach(user_id=u.id)
    session.add(c)
    await session.flush()
    await wallet.apply(session, c.id, 100, "admin_adjust")
    real_balance = wallet.balance
    calls = {"n": 0}

    async def flaky_balance(s, coach_id):
        calls["n"] += 1
        if calls["n"] == 1:
            return 500   # stale read: another transaction already spent it
        return await real_balance(s, coach_id)

    monkeypatch.setattr(wallet, "balance", flaky_balance)
    tx = await wallet.try_debit_capped(session, c.id, 500, "referral_reversal", ref="cap-1")
    assert tx is not None and tx.amount == -100
    assert await real_balance(session, c.id) == 0


# ---------------- cleanup commit ordering ----------------
async def test_purge_receipts_removes_files_only_after_rows_cleared(session, tmp_path):
    from app.database.models import Invoice as Inv
    from app.services import scheduler
    from app.services.storage import LocalStorage
    storage = LocalStorage(tmp_path)
    u = User(telegram_id=7400, role=Role.COACH, full_name="C")
    session.add(u)
    await session.flush()
    c = Coach(user_id=u.id)
    session.add(c)
    await session.flush()
    rel = storage.new_path("receipts", "jpg")
    storage.write(rel, b"img")
    inv = Inv(coach_id=c.id, plan=Plan.MONTHLY, amount=1, status=InvoiceStatus.APPROVED,
              expires_at=utcnow(), receipt_path=rel, receipt_hash="h",
              reviewed_at=utcnow() - timedelta(hours=25), original_amount=1, wallet_used=0, credits=0)
    session.add(inv)
    await session.flush()
    await scheduler.purge_receipts(session, storage, utcnow())
    assert inv.receipt_path is None and not storage.exists(rel)


# ---------------- consistent subscription display everywhere ----------------
async def test_subscription_status_is_identical_across_coach_and_admin_views(client, session_factory):
    from app.services import admin_user_service
    from app.utils.dates import fmt_date

    coach_id, _ = await seed_coach(session_factory)
    async with session_factory() as s:
        coach = await s.get(Coach, coach_id)
        snap = await subs.status_snapshot(s, coach)
        user = (await s.execute(select(User).where(User.telegram_id == COACH_TG_ID))).scalar_one()
        overview = await admin_user_service.overview(s, user)

    me = await (await client.get("/api/me", headers=auth(COACH_TG_ID))).json()
    assert me["subscription"] == overview["subscription"] == fmt_date(snap["end"])
    assert me["subscriptionDaysLeft"] == overview["subscription_days_left"] == snap["days_left"] == 30
    assert me["subscriptionPlan"] == overview["subscription_plan"] == snap["plan"]
    assert subs.status_line(snap) == f"✅ اشتراک فعال تا {fmt_date(snap['end'])} (30 روز مانده)"

    detail = await (await client.get(f"/api/admin/coaches/{coach_id}", headers=auth(ADMIN_TG_ID))).json()
    assert detail["until"] == fmt_date(snap["end"])
    assert detail["subscriptionActive"] is True
    assert detail["subscriptionDaysLeft"] == snap["days_left"]
    assert detail["subscriptionPlan"] == snap["plan"]

    rows = await (await client.get("/api/admin/coaches", headers=auth(ADMIN_TG_ID))).json()
    row = next(r for r in rows if r["id"] == coach_id)
    assert row["until"] == fmt_date(snap["end"])
    assert row["subscriptionActive"] is True
    assert row["subscriptionDaysLeft"] == snap["days_left"]


async def test_status_map_bulk_matches_status_snapshot(session):
    now = utcnow()
    coaches = []
    for tg in (8811, 8812, 8813):
        u = User(telegram_id=tg, role=Role.COACH, full_name=f"C{tg}")
        session.add(u)
        await session.flush()
        c = Coach(user_id=u.id)
        session.add(c)
        await session.flush()
        coaches.append(c)
    await subs.grant_days(session, coaches[0].id, 30, Plan.MONTHLY)
    await subs.grant_days(session, coaches[1].id, 10, Plan.YEARLY)
    coaches[2].demo_started_at = now
    coaches[2].demo_expires_at = now + timedelta(days=3)
    await session.flush()
    bulk = await subs.status_map(session, coaches)
    for c in coaches:
        assert bulk[c.id] == await subs.status_snapshot(session, c)


async def test_active_subscription_is_not_blocked_by_stale_expired_demo(client, session_factory):
    coach_id, _ = await seed_coach(session_factory)
    async with session_factory() as s:
        coach = await s.get(Coach, coach_id)
        coach.demo_started_at = utcnow() - timedelta(days=5)
        coach.demo_expires_at = utcnow() - timedelta(days=2)
        coach.demo_converted_at = None
        await s.commit()
    # Paid access is active, so the Mini App must behave like the bot and not return 403.
    r = await client.get("/api/wallet", headers=auth(COACH_TG_ID))
    assert r.status == 200, await r.text()
    me = await (await client.get("/api/me", headers=auth(COACH_TG_ID))).json()
    assert me["subscriptionActive"] is True and me["subscriptionDaysLeft"] == 30
    assert me["demoActive"] is False
