"""Regression tests for defects found in the December 2026 audit. Each one failed before its fix."""
from datetime import timedelta

from aiohttp import FormData
from sqlalchemy import select

from app.database.models import (
    CodeKind, Coach, Exercise, Invoice, InvoiceStatus, Plan, Program, Role, User,
)
from app.services import (
    cleanup_service, code_service, credit_service, entitlement_service, payment_service as pay,
    program_service as ps, subscription_service as subs, wallet_service as wallet,
)
from app.services.storage import LocalStorage
from app.utils.dates import utcnow
from tests.conftest import ADMIN_TG_ID, COACH_TG_ID
from tests.test_webapp_api import SETTINGS, auth, client, seed_coach  # noqa: F401  (client is a fixture)


async def _coach(s, tg=COACH_TG_ID, *, demo_days=None) -> Coach:
    u = User(telegram_id=tg, role=Role.COACH, full_name="C")
    s.add(u)
    await s.flush()
    c = Coach(user_id=u.id)
    s.add(c)
    await s.flush()
    if demo_days is not None:
        c.demo_started_at = utcnow()
        c.demo_expires_at = utcnow() + timedelta(days=demo_days)
        await subs.grant_days(s, c.id, demo_days, Plan.TRIAL)
        await credit_service.add(s, c.id, 5, "demo", f"demo:{c.id}")
    await s.refresh(c, ["user"])
    return c


async def _after_demo(s, tmp_path):
    return await cleanup_service.purge_expired_demos(s, LocalStorage(tmp_path), utcnow() + timedelta(days=4))


# ---------------- demo accounts ----------------
async def test_admin_granted_days_convert_demo_so_cleanup_keeps_data(session, tmp_path):
    c = await _coach(session, demo_days=3)
    await subs.grant_days(session, c.id, 30, Plan.MANUAL)
    assert c.demo_converted_at is not None
    assert await _after_demo(session, tmp_path) == []
    assert (await entitlement_service.for_coach(session, c)).access_state == "paid"


async def test_cleanup_spares_coach_already_granted_days_before_this_fix(session, tmp_path):
    """Rows written by the old code: manual subscription present but demo never marked converted."""
    from app.database.models import Subscription
    c = await _coach(session, demo_days=3)
    session.add(Subscription(coach_id=c.id, plan=Plan.MANUAL, starts_at=utcnow(),
                             ends_at=utcnow() + timedelta(days=30)))
    await session.flush()
    assert await _after_demo(session, tmp_path) == []


async def test_stale_active_demo_is_converted_when_paid_days_exist(session):
    """Old rows: paid days were added while the demo was still marked active."""
    from app.database.models import Subscription
    c = await _coach(session, demo_days=3)
    session.add(Subscription(coach_id=c.id, plan=Plan.MANUAL, starts_at=utcnow(),
                             ends_at=utcnow() + timedelta(days=5)))
    await session.flush()
    assert (await subs.status_snapshot(session, c))["demo_active"] is True
    assert await cleanup_service.reconcile_demos(session) == 1
    assert c.demo_converted_at is not None and c.demo_expires_at is None
    snap = await subs.status_snapshot(session, c)
    assert snap["demo_active"] is False and snap["active"] is True
    assert await cleanup_service.reconcile_demos(session) == 0   # idempotent


async def test_cleanup_waits_while_a_receipt_is_under_review(session, tmp_path):
    c = await _coach(session, demo_days=3)
    session.add(Invoice(coach_id=c.id, plan=Plan.MONTHLY, amount=1, status=InvoiceStatus.RECEIPT_SENT,
                        expires_at=utcnow()))
    await session.flush()
    assert await _after_demo(session, tmp_path) == []


async def test_demo_usage_is_not_deducted_from_paid_credits(session):
    c = await _coach(session, demo_days=3)
    assert await credit_service.consume(session, c.id, "plan:a")
    assert await credit_service.consume(session, c.id, "plan:b")
    await subs.grant_days(session, c.id, 30, Plan.MONTHLY)
    assert await credit_service.balance(session, c.id) == 15
    b = await credit_service.breakdown(session, c.id)
    assert b["remaining"] == 15
    assert b["included"] + b["purchased"] + b["admin"] + b["demo"] - b["used"] == 15
    for i in range(15):
        assert await credit_service.consume(session, c.id, f"paid:{i}")
    assert not await credit_service.consume(session, c.id, "paid:extra")  # unused demo credits are gone
    assert await credit_service.balance(session, c.id) == 0


# ---------------- wallet ----------------
async def test_new_invoice_reuses_wallet_money_held_by_the_replaced_one(session):
    c = await _coach(session)
    await wallet.apply(session, c.id, 400_000, "admin_adjust")
    first = await pay.create_invoice(session, SETTINGS, c.id, Plan.MONTHLY)
    assert first.wallet_used == 400_000
    second = await pay.create_invoice(session, SETTINGS, c.id, Plan.MONTHLY)
    assert second.wallet_used == 400_000 and second.amount == 600_000
    assert await wallet.balance(session, c.id) == 0


async def test_athlete_invite_refunds_wallet_of_cancelled_invoice(session):
    owner = await _coach(session, 111)
    buyer = User(telegram_id=222, full_name="B")
    session.add(buyer)
    await session.flush()
    row = await pay.coach_for_purchase(session, buyer.id)
    await wallet.apply(session, row.id, 400_000, "admin_adjust")
    inv = await pay.create_invoice(session, SETTINGS, row.id, Plan.MONTHLY)
    raw = await code_service.create_code(
        session, kind=CodeKind.ATHLETE_INVITE, created_by_user_id=owner.user_id, coach_id=owner.id)
    await code_service.redeem(session, buyer, raw, admin_ids=frozenset())
    await session.refresh(inv)
    assert inv.status == InvoiceStatus.CANCELLED
    assert await wallet.balance(session, row.id) == 400_000


# ---------------- Mini App API ----------------
def _plan(title, ex_id, reps="10"):
    return {"title": title, "sessions": [{"items": [{"id": ex_id, "sets": "3", "reps": reps}]}]}


async def _credits(client):
    return (await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json())["credits"]["remaining"]


async def test_coach_cannot_customize_branding_or_profile(client, session_factory):
    await seed_coach(session_factory)
    r = await client.post("/api/profile", headers=auth(COACH_TG_ID), json={"display_name": "New Name"})
    assert r.status in (404, 405)
    r = await client.post("/api/profile", headers=auth(COACH_TG_ID),
                          json={"contact_phone": "09120000000", "brand_color": "blue"})
    assert r.status in (404, 405)
    r = await client.post("/api/profile/logo", headers=auth(COACH_TG_ID))
    assert r.status in (404, 405)
    me = await (await client.get("/api/me", headers=auth(COACH_TG_ID))).json()
    assert "branding" not in me


async def test_reusing_edit_id_with_new_content_is_charged(client, session_factory):
    _, ex = await seed_coach(session_factory)
    p = await (await client.post("/api/plans", headers=auth(COACH_TG_ID), json=_plan("P1", ex))).json()
    url = f"/api/plans/{p['id']}"
    for title in ("A1", "B1"):
        r = await client.put(url, headers=auth(COACH_TG_ID), json={"edit_id": "same", "title": title})
        assert r.status == 200
    assert await _credits(client) == 0
    r = await client.put(url, headers=auth(COACH_TG_ID), json={"edit_id": "same", "title": "C1"})
    assert r.status == 400


async def test_same_content_dedupes_only_with_same_request_id(client, session_factory):
    _, ex = await seed_coach(session_factory)
    body = _plan("Same", ex, "10")
    a = await (await client.post("/api/plans", headers=auth(COACH_TG_ID),
                                 json=body | {"request_id": "r1"})).json()
    retry = await (await client.post("/api/plans", headers=auth(COACH_TG_ID),
                                     json=body | {"request_id": "r1"})).json()
    identical = await (await client.post("/api/plans", headers=auth(COACH_TG_ID),
                                         json=body | {"request_id": "r2"})).json()
    other = await (await client.post("/api/plans", headers=auth(COACH_TG_ID),
                                     json=_plan("Same", ex, "5"))).json()
    assert retry["id"] == a["id"]
    assert len({a["id"], identical["id"], other["id"]}) == 3


async def test_plan_containing_an_archived_exercise_stays_editable(client, session_factory):
    _, ex = await seed_coach(session_factory)
    p = await (await client.post("/api/plans", headers=auth(COACH_TG_ID), json=_plan("P1", ex))).json()
    async with session_factory() as s:
        (await s.get(Exercise, ex)).is_archived = True
        await s.commit()
    r = await client.put(f"/api/plans/{p['id']}", headers=auth(COACH_TG_ID),
                         json=_plan("Renamed", ex) | {"edit_id": "x"})
    assert r.status == 200, await r.text()
    assert (await r.json())["sessionsData"][0]["items"][0]["name"] == "اسکات"
    # but it still cannot be added to a new plan
    r = await client.post("/api/plans", headers=auth(COACH_TG_ID), json=_plan("New", ex))
    assert r.status == 400


async def test_unconfirmed_draft_cannot_be_exported_for_free(client, session_factory):
    coach_id, ex = await seed_coach(session_factory)
    async with session_factory() as s:
        d = await ps.create_draft(s, coach_id, None, "Draft")
        await ps.add_exercise(s, d, await s.get(Exercise, ex))
        await s.commit()
        pid = d.id
    r = await client.post(f"/api/plans/{pid}/xlsx", headers=auth(COACH_TG_ID))
    assert r.status == 400


async def test_admin_discounts_with_expiry_load(client, session_factory):
    body = {"code": "SPRING", "kind": "percent", "value": 10, "expires_at": "2030-01-01T00:00:00Z"}
    r = await client.post("/api/admin/discounts", headers=auth(ADMIN_TG_ID), json=body)
    assert r.status == 200, await r.text()
    for path in ("/api/admin/discounts", "/api/admin/finance"):
        r = await client.get(path, headers=auth(ADMIN_TG_ID))
        assert r.status == 200, await r.text()


async def test_dashboard_pending_means_receipts_awaiting_review_and_duplicates_are_flagged(client, session_factory):
    coach_id, _ = await seed_coach(session_factory)
    async with session_factory() as s:
        for status in (InvoiceStatus.PENDING, InvoiceStatus.RECEIPT_SENT, InvoiceStatus.APPROVED):
            s.add(Invoice(coach_id=coach_id, plan=Plan.MONTHLY, amount=1, status=status, expires_at=utcnow(),
                          receipt_hash="h" if status != InvoiceStatus.PENDING else None))
        await s.commit()
    d = await (await client.get("/api/admin/dashboard", headers=auth(ADMIN_TG_ID))).json()
    assert d["finance"]["pending_payments"] == 1
    rows = await (await client.get("/api/admin/payments", headers=auth(ADMIN_TG_ID))).json()
    assert rows[0]["duplicate_of"]


async def test_exercise_upload_between_12_and_20_mb_reaches_validation(client, session_factory):
    _, ex = await seed_coach(session_factory)
    form = FormData()
    form.add_field("file", b"\0" * (13 * 1024 * 1024), filename="a.gif")
    r = await client.post(f"/api/admin/exercises/{ex}/media/gif", headers=auth(ADMIN_TG_ID), data=form)
    assert r.status == 400, r.status  # rejected for its content, not with 413


async def test_static_files_are_compressed_and_fonts_are_self_hosted(client):
    r = await client.get("/app.js", headers={"Accept-Encoding": "gzip"})
    assert r.headers.get("Content-Encoding") == "gzip"
    for path in ("/app.css", "/fonts/Vazirmatn-Regular.ttf"):
        assert (await client.get(path)).status == 200
    assert (await client.get("/fonts/OFL.txt")).status == 404
    assert "fonts.googleapis.com" not in await (await client.get("/app")).text()


async def test_guessing_discount_codes_is_rate_limited(client, session_factory):
    await seed_coach(session_factory)
    codes = []
    for i in range(45):
        r = await client.post("/api/checkout/quote", headers=auth(COACH_TG_ID),
                              json={"plan": "MONTHLY", "discount_code": f"NOPE{i}"})
        codes.append(r.status)
    assert codes[0] == 400 and codes[-1] == 429


async def test_one_failing_background_job_does_not_undo_the_others(session, tmp_path, monkeypatch):
    from app.services import scheduler
    c = await _coach(session)
    await wallet.apply(session, c.id, 400_000, "admin_adjust")
    inv = await pay.create_invoice(session, SETTINGS, c.id, Plan.MONTHLY)
    inv.expires_at = utcnow() - timedelta(minutes=1)
    await session.commit()
    cid, iid = c.id, inv.id

    async def boom(*_):
        raise RuntimeError("boom")
    monkeypatch.setattr(scheduler, "JOBS", (scheduler._expire_invoices, boom, scheduler._purge_plans))

    class Bot:
        async def send_message(self, *a, **k):
            pass
    await scheduler.run_once(Bot(), session, SETTINGS, LocalStorage(tmp_path))
    session.expire_all()
    assert (await session.get(Invoice, iid)).status == InvoiceStatus.EXPIRED
    assert await wallet.balance(session, cid) == 400_000
