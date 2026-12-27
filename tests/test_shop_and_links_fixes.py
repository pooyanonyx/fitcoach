"""Regression tests: shop subscription visibility, public-link reuse, and shown link expiry."""
from datetime import timedelta
from urllib.parse import urlparse

from sqlalchemy import select

from app.database.models import Plan, Program, Product, Role, User
from app.services import payment_service as pay, plan_links, program_service as ps, subscription_service as subs
from app.utils.dates import as_utc, fmt_date, utcnow
from tests.test_webapp_api import SETTINGS, auth, client, seed_coach  # noqa: F401


def _plan_body(ex_id):
    return {"title": "برنامه عمومی", "athlete": {"name": "علی"},
            "sessions": [{"title": "جلسه اول", "items": [{"id": ex_id, "sets": "3", "reps": "10"}]}]}


async def test_shop_keeps_active_subscription_products_visible_and_purchasable(client, session_factory):
    coach_id, _ = await seed_coach(session_factory)
    # The seeded coach has an active subscription and credits; subscriptions must still appear.
    r = await client.get("/api/shop", headers=auth(2002, first_name="Coach"))
    assert r.status == 200, await r.text()
    shop = await r.json()
    assert {p["code"] for p in shop["subscriptions"]} >= {"sub_monthly", "sub_yearly"}
    assert shop["monthly"] > 0 and shop["yearly"] > 0

    # Deactivate the default monthly product and add an active replacement for the same plan.
    async with session_factory() as s:
        old_monthly = await pay.subscription_product(s, Plan.MONTHLY)
        await pay.update_product(s, old_monthly, active=False)
        replacement = await pay.create_product(
            s, title="اشتراک ماهانه ویژه", credits=0, price=777_000,
            kind="subscription", plan=Plan.MONTHLY)
        await s.commit()
        old_id, new_id = old_monthly.id, replacement.id

    shop2 = await (await client.get("/api/shop", headers=auth(2002, first_name="Coach"))).json()
    monthly_codes = [p["id"] for p in shop2["subscriptions"] if p["plan"] == "MONTHLY"]
    assert monthly_codes == [new_id] and old_id not in monthly_codes

    # Plan-only purchase path must pick the active replacement, not the inactive default.
    r = await client.post("/api/checkout/quote", headers=auth(2002, first_name="Coach"),
                          json={"plan": "MONTHLY", "use_wallet": False})
    assert r.status == 200, await r.text()
    assert (await r.json())["price"] == 777_000

    # Bot subscription menu reads the same active products.
    from app.handlers.coach import subscription as sub_handler
    from app.security.authorization import AuthContext
    async with session_factory() as s:
        coach_user = (await s.execute(select(User).where(User.telegram_id == 2002))).scalar_one()
        text, markup = await sub_handler._sub_menu_payload(
            s, AuthContext(telegram_id=2002, user_id=coach_user.id, role=Role.COACH), SETTINGS)
    markup_text = str(markup.model_dump_json())
    assert "sub:buy:MONTHLY" in markup_text and "sub:buy:YEARLY" in markup_text
    assert "فعالی برای خرید تنظیم نشده" not in text

    # If no active product exists for a plan, the plan-only path cannot sell the inactive row.
    async with session_factory() as s:
        row = await s.get(Product, new_id)
        await pay.update_product(s, row, active=False)
        await s.commit()
    r = await client.post("/api/checkout/quote", headers=auth(2002, first_name="Coach"),
                          json={"plan": "MONTHLY", "use_wallet": False})
    assert r.status == 400
    # Credit packages and the yearly product are unaffected.
    shop3 = await (await client.get("/api/shop", headers=auth(2002, first_name="Coach"))).json()
    assert shop3["packages"] and any(p["plan"] == "YEARLY" for p in shop3["subscriptions"])
    assert coach_id


async def test_public_link_reuses_valid_existing_link_and_shows_renewal_plan(client, session_factory):
    _, ex_id = await seed_coach(session_factory)
    plan_links.base_url = "https://fit.example.com"
    try:
        p = await (await client.post("/api/plans", headers=auth(2002, first_name="Coach"),
                                     json=_plan_body(ex_id))).json()
        pid = p["id"]
        # Make the internal idle deadline (10 days) earlier than the subscription end (30 days).
        async with session_factory() as s:
            row = await s.get(Program, pid)
            row.share_active_at = utcnow()
            await s.commit()
            sub_end = await subs.active_until(s, row.coach_id)
            assert plan_links.idle_deadline(row) < sub_end

        r1 = await client.post(f"/api/plans/{pid}/link", headers=auth(2002, first_name="Coach"))
        assert r1.status == 200, await r1.text()
        first = await r1.json()
        path = urlparse(first["url"]).path
        # The shown expiry is the subscription end, not the internal 10-day idle cleanup.
        assert first["until"] == fmt_date(sub_end, True)
        assert (await client.get(path)).status == 200

        r2 = await client.post(f"/api/plans/{pid}/link", headers=auth(2002, first_name="Coach"))
        assert r2.status == 200, await r2.text()
        second = await r2.json()
        assert second["url"] == first["url"] and second["until"] == first["until"]

        detail = await (await client.get(f"/api/plans/{pid}", headers=auth(2002, first_name="Coach"))).json()
        assert detail["link_url"] == first["url"]
        assert detail["until"] == fmt_date(sub_end, True)

        # Reusing the link refreshes activity and keeps the existing link functional.
        async with session_factory() as s:
            row = await s.get(Program, pid)
            old_activity = utcnow() - timedelta(days=2)
            row.share_active_at = old_activity
            await s.commit()
        r3 = await client.post(f"/api/plans/{pid}/link", headers=auth(2002, first_name="Coach"))
        assert (await r3.json())["url"] == first["url"]
        async with session_factory() as s:
            row = await s.get(Program, pid)
            assert as_utc(row.share_active_at) > old_activity
        assert (await client.get(path)).status == 200
    finally:
        plan_links.base_url = ""


async def test_link_display_expiry_is_separate_from_idle_cleanup(session):
    coach_user = User(telegram_id=9101, role=Role.COACH, full_name="C")
    session.add(coach_user)
    await session.flush()
    from app.database.models import Coach
    coach = Coach(user_id=coach_user.id)
    session.add(coach)
    await session.flush()
    await subs.grant_days(session, coach.id, 30, Plan.MONTHLY)
    sub_end = await subs.active_until(session, coach.id)
    p = await ps.create_draft(session, coach.id, None, "P")
    p.share_token = "a" * 32
    p.share_active_at = utcnow()
    await session.flush()

    idle = plan_links.idle_deadline(p)
    assert idle < sub_end
    # Display expiry follows the subscription, even though the internal idle deadline is sooner.
    assert plan_links.expires_at(p, sub_end) == sub_end
    assert plan_links.alive(p, sub_end)
    # Internal cleanup still uses the idle deadline; display expiry stays the subscription end.
    later = idle + timedelta(seconds=1)
    assert not plan_links.alive(p, sub_end, later)
    assert plan_links.expires_at(p, sub_end) == sub_end
    assert "۱۰ روز" not in plan_links.RULES
