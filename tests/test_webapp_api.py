"""آزمون API و Mini App: احراز هویت initData، مجوز نقش، برنامه‌ها، کیف پول، معرفی و امور مالی ادمین."""
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest
from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy import select

from app.bot.setup import create_bot
from app.database.models import AuditLog, Coach, Exercise, Plan, Role, Subscription, User, WalletTransaction
from app.public_web import create_app
from app.services import credit_service, program_service as ps, referral_service as refs, subscription_service as subs
from app.services.storage import LocalStorage
from app.utils.dates import utcnow
from tests.conftest import ADMIN_TG_ID, COACH_TG_ID, FakeTelegramSession, make_settings

BOT_TOKEN = "123456789:AAExampleTokenForTestsOnly_abcdefghijklmnop"
SETTINGS = make_settings(CARD_NUMBER="6037997000000000", CARD_OWNER="Test", PRICE_MONTHLY=1_000_000,
                         PRICE_CREDITS_20=500_000)
ATHLETE_TG_ID = 7007


def init_data(tg_id: int, first_name: str = "U", username: str = "u", age: int = 0) -> str:
    user = json.dumps({"id": tg_id, "first_name": first_name, "username": username}, separators=(",", ":"))
    fields = {"auth_date": str(int(time.time()) + age), "query_id": "AAE", "user": user}
    check = "\n".join(f"{k}={fields[k]}" for k in sorted(fields))
    secret = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


def auth(tg_id: int, **kw) -> dict:
    return {"Authorization": "tma " + init_data(tg_id, **kw)}


@pytest.fixture
async def client(session_factory, tmp_path):
    bot = create_bot(SETTINGS, session=FakeTelegramSession())
    app = create_app(session_factory, LocalStorage(tmp_path), bot, SETTINGS)
    async with TestClient(TestServer(app)) as c:
        yield c


async def seed_coach(session_factory):
    async with session_factory() as s:
        u = User(telegram_id=COACH_TG_ID, role=Role.COACH, full_name="Coach")
        s.add(u)
        await s.flush()
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        await subs.grant_days(s, c.id, 30, Plan.MANUAL)
        await credit_service.add(s, c.id, 3, "admin")
        ex = Exercise(coach_id=None, name="اسکات", muscle_group="پا")
        s.add(ex)
        await s.commit()
        return c.id, ex.id


async def test_api_auth_role_and_full_plan_wallet_referral_flow(client, session_factory):
    coach_id, ex_id = await seed_coach(session_factory)
    # بدون هویت / هویت جعلی / منقضی
    r = await client.get("/api/me")
    assert r.status == 401
    r = await client.get("/api/me", headers={"Authorization": "tma hash=bad"})
    assert r.status == 401
    r = await client.get("/api/me", headers=auth(COACH_TG_ID, age=-4000))
    assert r.status == 401

    r = await client.get("/api/me", headers=auth(COACH_TG_ID, first_name="Coach"))
    assert r.status == 200
    me = await r.json()
    assert me["role"] == "coach" and me["subscriptionActive"] is True
    assert me["credits"]["remaining"] == 3 and me["plans"] == []
    assert me["referral_link"].startswith("https://t.me/imfitcoach_bot?start=ref_")

    # ساخت برنامه: نام ورزشکار لازم است و ۱ اعتبار مصرف می‌شود
    r = await client.post("/api/plans", headers=auth(COACH_TG_ID),
                          json={"title": "P1", "sessions": [{"title": "S1", "items": [{"id": ex_id, "sets": "3", "reps": "10"}]}]})
    assert r.status == 400
    body = {"title": "P1", "athlete": {"name": "علی", "weight": "80", "height": "180", "notes": "زانو"},
            "sessions": [{"title": "جلسه اول", "items": [{"id": ex_id, "sets": "3", "reps": "10"}]}]}
    r = await client.post("/api/plans", headers=auth(COACH_TG_ID), json=body)
    assert r.status == 200, await r.text()
    p1 = await r.json()
    assert p1["athlete_name"] == "علی" and p1["athlete_weight"] == "80" and p1["athlete_height"] == "180"
    assert p1["athlete_notes"] == "زانو" and p1["items"] == 1 and p1["confirmed"] is True
    r = await client.get("/api/wallet", headers=auth(COACH_TG_ID))
    assert (await r.json())["credits"]["remaining"] == 2

    # هر ویرایش برنامه‌ی ذخیره‌شده ۱ اعتبار؛ edit_id یکسان دو بار شارژ نمی‌کند
    edit1 = {"edit_id": "edit-one", "athlete": {"name": "علی", "weight": "82", "height": "181", "notes": "ok"}}
    r = await client.put(f"/api/plans/{p1['id']}", headers=auth(COACH_TG_ID), json=edit1)
    assert r.status == 200, await r.text()
    p1b = await r.json()
    assert p1b["athlete_weight"] == "82" and p1b["athlete_notes"] == "ok"
    assert (await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json())["credits"]["remaining"] == 1
    r = await client.put(f"/api/plans/{p1['id']}", headers=auth(COACH_TG_ID), json=edit1)
    assert r.status == 200
    assert (await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json())["credits"]["remaining"] == 1

    # واگذاری به ورزشکار دیگر: ۱ اعتبار دیگر
    r = await client.put(f"/api/plans/{p1['id']}", headers=auth(COACH_TG_ID),
                         json={"edit_id": "edit-two", "athlete": {"name": "رضا", "weight": "90", "height": "185"}})
    assert r.status == 200 and (await r.json())["athlete_name"] == "رضا"
    assert (await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json())["credits"]["remaining"] == 0

    # بدون اعتبار: ویرایش ذخیره‌شده و ساخت برنامه‌ی جدید رد می‌شود
    r = await client.put(f"/api/plans/{p1['id']}", headers=auth(COACH_TG_ID),
                         json={"edit_id": "edit-three", "athlete": {"name": "رضا", "weight": "99"}})
    assert r.status == 400 and "اعتبار" in (await r.json())["error"]
    r = await client.post("/api/plans", headers=auth(COACH_TG_ID),
                          json={"title": "P2", "athlete": {"name": "علی"},
                                "sessions": [{"items": [{"id": ex_id}]}]})
    assert r.status == 400 and "اعتبار" in (await r.json())["error"]
    async with session_factory() as s:
        await credit_service.add(s, coach_id, 1, "admin")
        await s.commit()
    # کپی برای ورزشکار دیگر: ۱ اعتبار
    r = await client.post("/api/plans", headers=auth(COACH_TG_ID),
                          json={"title": "کپی", "copy_from": p1["id"], "athlete": {"name": "سارا"}})
    assert r.status == 200, await r.text()
    cp = await r.json()
    assert cp["athlete_name"] == "سارا" and cp["items"] == 1 and cp["id"] != p1["id"]
    assert (await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json())["credits"]["remaining"] == 0

    # فروشگاه سه بسته‌ی رسمی و فاکتور با کیف پول/کد تخفیف/کد معرف
    r = await client.get("/api/shop", headers=auth(COACH_TG_ID))
    shop = await r.json()
    assert [(p["code"], p["credits"], p["price"]) for p in shop["packages"]] == [
        ("credits_5", 5, 100_000), ("credits_10", 10, 150_000), ("credits_15", 15, 180_000)]
    assert shop["card"]
    admin = auth(ADMIN_TG_ID, first_name="Admin")
    r = await client.post("/api/admin/discounts", headers=admin,
                          json={"code": "OFF20", "kind": "percent", "value": 20, "max_uses": 2, "applies_to": "credits"})
    assert r.status == 200, await r.text()
    pkg = shop["packages"][1]
    r = await client.post("/api/checkout/quote", headers=auth(COACH_TG_ID),
                          json={"product_id": pkg["id"], "use_wallet": True, "discount_code": "off20"})
    assert r.status == 200, await r.text()
    q = await r.json()
    assert (q["price"], q["discount_amount"], q["payable"], q["wallet_used"]) == (150_000, 30_000, 120_000, 0)
    r = await client.post("/api/invoices", headers=auth(COACH_TG_ID),
                          json={"product_id": pkg["id"], "discount_code": "OFF20"})
    assert r.status == 200
    inv = await r.json()
    assert inv["statusKey"] == "PENDING" and inv["amount"] == 120_000 and inv["original"] == 150_000
    r = await client.post(f"/api/invoices/{inv['id']}/receipt", headers=auth(COACH_TG_ID), data={"text": "پیگیری 123"})
    assert r.status == 200, await r.text()
    # ادمین تأیید می‌کند → ۱۰ اعتبار اضافه و کد تخفیف مصرف می‌شود
    r = await client.get("/api/admin/payments", headers=admin)
    assert r.status == 200 and [i["id"] for i in await r.json()] == [inv["id"]]
    r = await client.post(f"/api/admin/payments/{inv['id']}/approve", headers=admin)
    assert r.status == 200
    assert (await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json())["credits"]["remaining"] == 10

    # معرفی: اعتبارسنجی کد بدون ثبت/پاداش؛ اعمال واقعی هنگام خرید
    r = await client.get("/api/referral", headers=auth(COACH_TG_ID))
    ref_info = await r.json()
    assert ref_info["code"] and ref_info["link"].endswith("start=ref_" + ref_info["code"])
    r = await client.post("/api/referral/apply", headers=auth(9009, first_name="New"), json={"code": ref_info["code"]})
    assert r.status == 200 and (await r.json())["valid"] is True and (await r.json())["applied"] is False
    r = await client.post("/api/referral/apply", headers=auth(COACH_TG_ID), json={"code": ref_info["code"]})
    assert r.status == 400


async def test_public_plan_link_needs_no_login_updates_and_dies_on_delete(client, session_factory):
    from urllib.parse import urlparse
    from app.services import plan_links
    _, ex_id = await seed_coach(session_factory)
    plan_links.base_url = "https://fit.example.com"
    try:
        r = await client.post("/api/plans", headers=auth(COACH_TG_ID, first_name="Coach"),
                              json={"title": "عمومی", "athlete": {"name": "علی", "weight": "80"},
                                    "sessions": [{"title": "S1", "items": [{"id": ex_id, "sets": "3"}]}]})
        assert r.status == 200
        pid = (await r.json())["id"]
        r = await client.post(f"/api/plans/{pid}/link", headers=auth(COACH_TG_ID, first_name="Coach"))
        assert r.status == 200
        url = (await r.json())["url"]
        assert url.startswith("https://fit.example.com/p/")
        path = urlparse(url).path
        page = await client.get(path)   # بدون هیچ هدر ورود
        assert page.status == 200
        html = await page.text()
        assert "عمومی" in html and "علی" in html and "۸۰" in html or "80" in html
        # ویرایش برنامه → همان لینک نسخه‌ی جدید را نشان می‌دهد
        r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG_ID, first_name="Coach"),
                             json={"title": "عمومی ۲", "athlete": {"name": "علی", "weight": "85"}})
        assert r.status == 200
        html2 = await (await client.get(path)).text()
        assert "عمومی ۲" in html2 and ("85" in html2 or "۸۵" in html2)
        # توکن نامعتبر
        assert (await client.get("/p/" + "z" * 32)).status == 404
        # حذف برنامه → لینک همان لحظه باطل
        r = await client.delete(f"/api/plans/{pid}", headers=auth(COACH_TG_ID, first_name="Coach"))
        assert r.status == 200
        assert (await client.get(path)).status == 404
    finally:
        plan_links.base_url = ""


async def test_api_admin_permissions_and_financial_audit(client, session_factory):
    coach_id, _ = await seed_coach(session_factory)
    # ورزشکار: بدون دسترسی مربی/ادمین
    async with session_factory() as s:
        s.add(User(telegram_id=ATHLETE_TG_ID, role=Role.ATHLETE, full_name="Ath"))
        await s.commit()
    assert (await client.get("/api/me", headers=auth(ATHLETE_TG_ID))).status == 200
    assert (await client.get("/api/wallet", headers=auth(ATHLETE_TG_ID))).status == 403
    assert (await client.get("/api/admin/coaches", headers=auth(ATHLETE_TG_ID))).status == 403
    # مربی: بدون دسترسی ادمین
    assert (await client.get("/api/admin/coaches", headers=auth(COACH_TG_ID, first_name="Coach"))).status == 403

    admin = auth(ADMIN_TG_ID, first_name="Admin")
    r = await client.get("/api/admin/coaches", headers=admin)
    assert r.status == 200
    rows = await r.json()
    assert len(rows) == 1 and rows[0]["id"] == coach_id and rows[0]["credits"] == 3
    # تنظیم دستی کیف پول فقط با دلیل
    r = await client.post(f"/api/admin/coaches/{coach_id}", headers=admin, json={"type": "wallet", "value": 500000})
    assert r.status == 400
    r = await client.post(f"/api/admin/coaches/{coach_id}", headers=admin,
                          json={"type": "wallet", "value": 500000, "reason": "واریز آزمایشی"})
    assert r.status == 200, await r.text()
    r = await client.post(f"/api/admin/coaches/{coach_id}", headers=admin,
                          json={"type": "wallet", "value": -600000, "reason": "کسر بیش از موجودی"})
    assert r.status == 400   # موجودی منفی نمی‌شود
    r = await client.get(f"/api/admin/coaches/{coach_id}", headers=admin)
    detail = await r.json()
    assert detail["wallet"] == 500000 and detail["transactions"][0]["kind"] == "admin_adjust"
    assert detail["transactions"][0]["description"] == "واریز آزمایشی"
    # اعتبار و روزها
    r = await client.post(f"/api/admin/coaches/{coach_id}", headers=admin,
                          json={"type": "credits", "value": 5, "reason": "هدیه"})
    assert r.status == 200
    r = await client.post(f"/api/admin/coaches/{coach_id}", headers=admin,
                          json={"type": "days", "value": 10, "reason": "تمدید"})
    assert r.status == 200
    detail = await (await client.get(f"/api/admin/coaches/{coach_id}", headers=admin)).json()
    assert detail["credits"]["remaining"] == 8 and detail["subscriptionActive"] is True
    # محصول جدید و امور مالی
    r = await client.post("/api/admin/products", headers=admin,
                          json={"title": "بسته ۵۰ اعتبار", "credits": 50, "price": 900000})
    assert r.status == 200, await r.text()
    pid = (await r.json())["id"]
    r = await client.put(f"/api/admin/products/{pid}", headers=admin, json={"active": False})
    assert r.status == 200 and (await r.json())["active"] is False
    r = await client.get("/api/admin/products", headers=admin)
    products = await r.json()
    assert any(p["id"] == pid and p["credits"] == 50 for p in products)
    r = await client.get("/api/admin/finance", headers=admin)
    fin = await r.json()
    assert fin["total_wallets"] == 500000 and fin["transactions"] and fin["referral_tiers"][0]["amount"] == 100000

    async with session_factory() as s:
        actions = [a.action for a in (await s.execute(select(AuditLog))).scalars()]
        assert "admin.wallet" in actions and "admin.credits" in actions and "product.created" in actions
        txs = (await s.execute(select(WalletTransaction))).scalars().all()
        assert len(txs) == 1 and txs[-1].balance_after == 500000   # کسر ناموفق تراکنشی ثبت نکرد


async def test_api_admin_dashboard_access_and_filters(client, session_factory):
    """داشبورد ادمین: دسترسی معتبر، رد مربی، احراز هویت نامعتبر، فیلتر روز و دیتابیس خالی."""
    from app.database.models import User, Coach, Role
    from app.services import credit_service, subscription_service as subs
    from app.database.models import Plan

    # دیتابیس خالی هم باید کار کند
    admin = auth(ADMIN_TG_ID, first_name="Admin")
    r = await client.get("/api/admin/dashboard", headers=admin)
    assert r.status == 200, await r.text()
    d = await r.json()
    assert d["users"]["total_coaches"] == 0
    assert "finance" in d and "activity" in d

    # فیلتر روز: مقدار خارج از محدوده clamp می‌شود
    r = await client.get("/api/admin/dashboard?days=400", headers=admin)
    assert r.status == 200
    assert (await r.json())["range_days"] == 365

    # فیلتر نامعتبر -> 400
    r = await client.get("/api/admin/dashboard?days=abc", headers=admin)
    assert r.status == 400

    # مربی دسترسی ندارد
    r = await client.get("/api/admin/dashboard", headers=auth(COACH_TG_ID, first_name="Coach"))
    assert r.status == 403

    # بدون احراز هویت
    r = await client.get("/api/admin/dashboard")
    assert r.status == 401

    # با داده‌ی مربی و فاکتور تأییدشده
    async with session_factory() as s:
        u = User(telegram_id=COACH_TG_ID, role=Role.COACH, full_name="Coach")
        s.add(u); await s.flush()
        c = Coach(user_id=u.id); s.add(c); await s.flush()
        await subs.grant_days(s, c.id, 30, Plan.MANUAL)
        await credit_service.add(s, c.id, 3, "admin")
        await s.commit()

    r = await client.get("/api/admin/dashboard?days=7", headers=admin)
    assert r.status == 200, await r.text()
    d = await r.json()
    assert d["users"]["total_coaches"] == 1
    assert d["users"]["paid_active"] == 1
