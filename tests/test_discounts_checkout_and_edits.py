"""آزمون‌های یکپارچه‌ی کد تخفیف، تسویه‌ی ترکیبی، ویرایش با اعتبار و پیش‌نمایش رسانه‌ی حرکات."""
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest
from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy import select

from app.bot.setup import create_bot
from app.database.models import (
    Coach, DiscountCode, DiscountRedemption, Exercise, Invoice, InvoiceStatus, Plan, Referral, Role,
    Subscription, User,
)
from app.public_web import create_app
from app.services import (
    credit_service, discount_service as disc, payment_service as pay, referral_service as refs,
    subscription_service as subs, wallet_service as wallet,
)
from app.services.storage import LocalStorage
from app.utils.dates import utcnow
from tests.conftest import ADMIN_TG_ID, FakeTelegramSession, make_settings

BOT_TOKEN = "123456789:AAExampleTokenForTestsOnly_abcdefghijklmnop"
SETTINGS = make_settings(CARD_NUMBER="6037997000000000", CARD_OWNER="Test", PRICE_MONTHLY=1_000_000,
                         PRICE_YEARLY=2_000_000, PRICE_CREDITS_20=500_000,
                         PRICE_CREDITS_5=100_000, PRICE_CREDITS_10=150_000, PRICE_CREDITS_15=180_000)
COACH_TG = 2002
ADMIN_TG = ADMIN_TG_ID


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


async def mk_admin(s):
    return await mk_user(s, ADMIN_TG, Role.ADMIN, "Admin")


# ------------------------------------------------------------------ discounts
async def test_discount_create_validate_update_and_limits(session):
    admin = await mk_admin(session)
    dc = await disc.create_code(session, code="off 20", kind="percent", value=20,
                                max_uses=2, applies_to="credits", created_by_user_id=admin.id)
    assert dc.code == "OFF20" and dc.applies_to == "credits" and dc.active
    with pytest.raises(disc.DiscountError, match="قبلاً"):
        await disc.create_code(session, code="OFF20", kind="fixed", value=1000)
    with pytest.raises(disc.DiscountError):
        await disc.create_code(session, code="BAD", kind="percent", value=101)
    with pytest.raises(disc.DiscountError):
        await disc.create_code(session, code="BAD2", kind="fixed", value=0)
    with pytest.raises(disc.DiscountError):
        await disc.create_code(session, code="BAD3", kind="percent", value=10, applies_to="other")

    got, amount = await disc.validate(session, "off20", product_kind="credits", price=150_000)
    assert got.id == dc.id and amount == 30_000
    with pytest.raises(disc.DiscountError, match="محصول"):
        await disc.validate(session, "OFF20", product_kind="subscription", price=1_000_000)
    await disc.update_code(session, dc, active=False)
    with pytest.raises(disc.DiscountError, match="غیرفعال"):
        await disc.validate(session, "OFF20", product_kind="credits", price=150_000)
    await disc.update_code(session, dc, active=True, applies_to=None, value=25, max_uses=1)
    _, amount = await disc.validate(session, "OFF20", product_kind="subscription", price=1_000_000)
    assert amount == 250_000
    # کد منقضی و کد تمام‌شده رد می‌شوند
    expired = await disc.create_code(session, code="OLD1", kind="fixed", value=1000,
                                    expires_at=utcnow().replace(year=utcnow().year - 1))
    with pytest.raises(disc.DiscountError, match="مهلت"):
        await disc.validate(session, "OLD1", product_kind="credits", price=150_000)
    dc.used_count = 1
    with pytest.raises(disc.DiscountError, match="ظرفیت"):
        await disc.validate(session, "OFF20", product_kind="credits", price=150_000)
    assert expired.code == "OLD1"


async def test_discount_cap_is_enforced_at_approval_without_oversell(session):
    admin = await mk_admin(session)
    dc = await disc.create_code(session, code="ONEUSE", kind="percent", value=10, max_uses=1)
    c1 = await pay.coach_for_purchase(session, (await mk_user(session, 5001)).id)
    c2 = await pay.coach_for_purchase(session, (await mk_user(session, 5002)).id)
    inv1 = await pay.create_invoice(session, SETTINGS, c1.id, Plan.MONTHLY, use_wallet=False,
                                    discount_code="ONEUSE")
    inv2 = await pay.create_invoice(session, SETTINGS, c2.id, Plan.MONTHLY, use_wallet=False,
                                    discount_code="ONEUSE")
    # هر دو فاکتور در انتظار ساخته می‌شوند ولی هنوز کدی مصرف نشده است
    assert dc.used_count == 0
    assert inv1.amount == inv2.amount == 900_000
    for i, inv in enumerate((inv1, inv2)):
        await pay.submit_receipt(session, inv, file_id="f", path=None, file_hash=f"hh{i}")
    inv1_id, inv2_id, dc_id, c1_id, c2_id, admin_id = inv1.id, inv2.id, dc.id, c1.id, c2.id, admin.id
    await session.commit()
    await pay.approve(session, inv1_id, admin_id)
    await session.refresh(dc)
    assert dc.used_count == 1
    assert await wallet.balance(session, c1_id) == 0   # خرید بدون معرف پاداش ندارد
    await session.commit()   # تأیید اول مثل هر درخواست واقعی مستقل ذخیره می‌شود
    with pytest.raises(pay.PaymentError, match="ظرفیت"):
        await pay.approve(session, inv2_id, admin_id)
    await session.rollback()   # بازگشت تراکنش ناموفق (همان کاری که لایه‌ی API/ربات می‌کند)
    dc = await session.get(DiscountCode, dc_id)
    assert dc.used_count == 1
    inv2_db = await session.get(Invoice, inv2_id)
    assert inv2_db.status == InvoiceStatus.RECEIPT_SENT   # تأیید نشده و اعتباری داده نشده
    assert await credit_service.balance(session, c2_id) == 0
    reds = (await session.execute(select(DiscountRedemption))).scalars().all()
    assert [r.invoice_id for r in reds] == [inv1_id]
    # لغو/رد فاکتور دوم کد را مصرف نمی‌کند و ظرفیت دست‌نخورده می‌ماند
    await pay.reject(session, inv2_id, admin_id, "ظرفیت کد تمام شد")
    await session.refresh(dc)
    assert dc.used_count == 1


async def test_combined_discount_wallet_referral_full_lifecycle(session):
    admin = await mk_admin(session)
    _, referrer = await mk_coach(session, 2100)
    code = await refs.get_or_create_code(session, referrer)
    buyer_user = await mk_user(session, 5100)
    buyer = await pay.coach_for_purchase(session, buyer_user.id)
    await wallet.apply(session, buyer.id, 40_000, "admin_adjust", ref="seed-wallet")
    dc = await disc.create_code(session, code="COMBO10", kind="percent", value=10, max_uses=5)
    await pay.ensure_default_products(session, SETTINGS)
    pkg = next(p for p in await pay.list_products(session, kind="credits") if p.code == "credits_10")

    q = await pay.quote(session, SETTINGS, buyer.id, product_id=pkg.id, use_wallet=True,
                        discount_code="combo10", referral_code=code.lower())
    # ۱۵۰٬۰۰۰ − ۱۰٪ (۱۵٬۰۰۰) = ۱۳۵٬۰۰۰؛ کیف پول ۴۰٬۰۰۰؛ قابل پرداخت ۹۵٬۰۰۰
    assert (q["price"], q["discount_amount"], q["wallet_used"], q["payable"]) == (150_000, 15_000, 40_000, 95_000)
    assert q["referral"]["code"] == code and q["referral_reward"] == 100_000

    inv = await pay.create_invoice(session, SETTINGS, buyer.id, product_id=pkg.id, use_wallet=True,
                                   discount_code="COMBO10", referral_code=code)
    assert (inv.amount, inv.original_amount, inv.discount_amount, inv.wallet_used) == (95_000, 150_000, 15_000, 40_000)
    assert inv.referral_code == code and await wallet.balance(session, buyer.id) == 0
    assert dc.used_count == 0   # تا تأیید مصرف نمی‌شود

    # رد رسید: کیف پول کامل برمی‌گردد، کد مصرف نمی‌شود، معرفی ثبت نمی‌شود
    await pay.submit_receipt(session, inv, file_id="f", path=None, file_hash="combo1")
    await pay.reject(session, inv.id, admin.id, "رسید ناقص")
    assert await wallet.balance(session, buyer.id) == 40_000
    assert (await session.get(DiscountCode, dc.id)).used_count == 0
    assert (await session.execute(select(Referral))).scalars().all() == []
    assert await wallet.balance(session, referrer.id) == 0
    assert await credit_service.balance(session, buyer.id) == 0

    # خرید دوباره با هر سه مزیت و تأیید ادمین
    inv2 = await pay.create_invoice(session, SETTINGS, buyer.id, product_id=pkg.id, use_wallet=True,
                                    discount_code="COMBO10", referral_code=code)
    await pay.submit_receipt(session, inv2, file_id="f", path=None, file_hash="combo2")
    await pay.approve(session, inv2.id, admin.id)
    await session.refresh(dc)
    assert dc.used_count == 1
    red = (await session.execute(select(DiscountRedemption))).scalars().one()
    assert (red.invoice_id, red.amount, red.coach_id) == (inv2.id, 15_000, buyer.id)
    assert await credit_service.balance(session, buyer.id) == 10
    # خریدار ۱۰۰٬۰۰۰ ثابت (موجودی پس از کسر کیف پول صفر بود) و معرف ۱۰۰٬۰۰۰ سطح اول
    assert await wallet.balance(session, buyer.id) == 100_000
    assert await wallet.balance(session, referrer.id) == 100_000
    ref_row = (await session.execute(select(Referral))).scalars().one()
    assert (ref_row.referrer_coach_id, ref_row.referred_user_id, ref_row.status,
            ref_row.reward_amount, ref_row.referred_reward, ref_row.first_invoice_id) == (
        referrer.id, buyer_user.id, "REWARDED", 100_000, 100_000, inv2.id)
    # کد معرف برای خرید دوم همان کاربر دیگر پذیرفته نمی‌شود
    with pytest.raises(pay.PaymentError, match="قبلاً"):
        await pay.create_invoice(session, SETTINGS, buyer.id, product_id=pkg.id, referral_code=code)

    # برگشت فاکتور: مزایا، اعتبار، کد تخفیف و پاداش هر دو طرف سازگار پس گرفته می‌شوند
    await pay.reverse_invoice(session, inv2.id, admin.id, "برگشت آزمایشی")
    await session.refresh(dc)
    assert dc.used_count == 0
    assert (await session.execute(select(DiscountRedemption))).scalars().all() == []
    await session.refresh(ref_row)
    assert ref_row.status == "REVERSED"
    assert await wallet.balance(session, referrer.id) == 0
    assert await wallet.balance(session, buyer.id) == 40_000   # پاداش پس گرفته و سهم کیف پول اصلی برگشت
    assert await credit_service.balance(session, buyer.id) == 0
    assert (await session.get(Invoice, inv2.id)).status == InvoiceStatus.REFUNDED


# ------------------------------------------------------------------ plan edit API / failure rollback
def init_data(tg_id: int, first_name: str = "U", username: str = "u") -> str:
    user = json.dumps({"id": tg_id, "first_name": first_name, "username": username}, separators=(",", ":"))
    fields = {"auth_date": str(int(time.time())), "query_id": "AAE", "user": user}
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


async def test_api_failed_edit_does_not_charge_and_successful_edit_charges_once(client, session_factory):
    async with session_factory() as s:
        u = await mk_user(s, COACH_TG, Role.COACH, "Coach")
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        await subs.grant_days(s, c.id, 30, Plan.MANUAL)
        await credit_service.add(s, c.id, 4, "admin")
        ex = Exercise(coach_id=None, name="اسکات", muscle_group="پا")
        s.add(ex)
        await s.flush()
        ex_id, coach_id = ex.id, c.id
        await s.commit()

    async def remaining():
        return (await (await client.get("/api/wallet", headers=auth(COACH_TG))).json())["credits"]["remaining"]

    r = await client.post("/api/plans", headers=auth(COACH_TG),
                          json={"title": "برنامه", "athlete": {"name": "علی"},
                                "sessions": [{"title": "S1", "items": [{"id": ex_id, "sets": "3", "reps": "10"}]}]})
    assert r.status == 200, await r.text()
    pid = (await r.json())["id"]
    assert await remaining() == 3

    # ویرایش ناموفق (عنوان خیلی کوتاه): خطا و بدون مصرف اعتبار و بدون تغییر داده
    r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG),
                         json={"edit_id": "bad-edit", "title": "x"})
    assert r.status == 400
    assert await remaining() == 3
    detail = await (await client.get(f"/api/plans/{pid}", headers=auth(COACH_TG))).json()
    assert detail["title"] == "برنامه"

    # ویرایش موفق: ۱ اعتبار
    r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG),
                         json={"edit_id": "ok-edit", "title": "برنامه دوم",
                               "sessions": [{"title": "S1", "items": [{"id": ex_id, "sets": "4"}]}]})
    assert r.status == 200, await r.text()
    assert (await r.json())["title"] == "برنامه دوم"
    assert await remaining() == 2
    # همان edit_id دوباره: بدون شارژ مجدد
    r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG),
                         json={"edit_id": "ok-edit", "title": "برنامه دوم"})
    assert r.status == 200 and await remaining() == 2
    # ویرایش جدید با edit_id تازه: ۱ اعتبار دیگر
    r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG),
                         json={"edit_id": "ok-edit-2", "notes": "یادداشت"})
    assert r.status == 200 and await remaining() == 1
    # مصرف همه‌ی اعتبار: ویرایش بعدی رد و داده بدون تغییر
    r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG),
                         json={"edit_id": "ok-edit-3", "title": "برنامه سوم"})
    assert r.status == 200 and await remaining() == 0
    r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG),
                         json={"edit_id": "fail-no-credit", "title": "نباید ذخیره شود"})
    assert r.status == 400 and "اعتبار" in (await r.json())["error"]
    assert await remaining() == 0
    detail = await (await client.get(f"/api/plans/{pid}", headers=auth(COACH_TG))).json()
    assert detail["title"] == "برنامه سوم"


# ------------------------------------------------------------------ exercise categories & media preview
async def test_exercise_categories_search_and_media_preview(client, session_factory, tmp_path):
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    async with session_factory() as s:
        u = await mk_user(s, COACH_TG, Role.COACH, "Coach")
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        await subs.grant_days(s, c.id, 30, Plan.MANUAL)
        ex1 = Exercise(coach_id=None, name="پرس سینه دمبل", muscle_group="سینه", equipment="|dumbbell|",
                       image_path="exercises/images/t.png", image_size=len(png),
                       video_url="https://example.com/v.mp4", instructions="مرحله اول\nمرحله دوم")
        ex2 = Exercise(coach_id=None, name="اسکات", muscle_group="پا")
        s.add_all([ex1, ex2])
        await s.flush()
        ex1_id = ex1.id
        await s.commit()
    store = LocalStorage(tmp_path)
    store.write("exercises/images/t.png", png)

    r = await client.get("/api/exercises", headers=auth(COACH_TG))
    assert r.status == 200
    data = await r.json()
    assert "سینه" in data["groups"] and "پا" in data["groups"] and data["kinds"] == ["gif", "image", "mp4", "url"]
    assert data["total"] == 2
    # فیلتر دسته‌بندی بدون جستجو
    r = await client.get("/api/exercises?group=" + "سینه", headers=auth(COACH_TG))
    rows = (await r.json())["items"]
    assert [x["name"] for x in rows] == ["پرس سینه دمبل"] and rows[0]["media"] == ["image", "url"]
    # جستجو همچنان کار می‌کند
    r = await client.get("/api/exercises?q=" + "اسکات", headers=auth(COACH_TG))
    assert [x["name"] for x in (await r.json())["items"]] == ["اسکات"]

    # جزئیات برای پیش‌نمایش: لیست رسانه‌ها و لینک ویدئو
    r = await client.get(f"/api/exercises/{ex1_id}", headers=auth(COACH_TG))
    assert r.status == 200
    detail = await r.json()
    assert detail["media"] == ["image", "url"] and detail["video_url"] == "https://example.com/v.mp4"
    assert detail["instructions"] == "مرحله اول\nمرحله دوم"
    # دریافت رسانه‌ی واقعی (تصویر) از طریق endpoint پیش‌نمایش
    r = await client.get(f"/api/exercises/{ex1_id}/media/image", headers=auth(COACH_TG))
    assert r.status == 200 and await r.read() == png
    # نوع رسانه‌ای که وجود ندارد → 404 (کلاینت پیام «رسانه‌ای ثبت نشده» نشان می‌دهد)
    r = await client.get(f"/api/exercises/{ex1_id}/media/gif", headers=auth(COACH_TG))
    assert r.status == 404
    # حرکت بدون رسانه: media خالی، بدون تغییر در برنامه
    r = await client.get(f"/api/exercises/{ex1_id + 1}", headers=auth(COACH_TG))
    assert (await r.json())["media"] == []


# ------------------------------------------------------------------ bot coach checkout flow
async def test_bot_coach_checkout_applies_discount_and_creates_invoice(session_factory):
    from datetime import datetime, timezone
    from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
    from app.bot.setup import create_bot, create_dispatcher
    from app.bot.keyboards.menus import C_SUB
    from app.database.models import Product

    fake = FakeTelegramSession()
    settings = make_settings(CARD_NUMBER="6037997000000000", CARD_OWNER="Test",
                             PRICE_MONTHLY=1_000_000, PRICE_YEARLY=2_000_000)
    dp = create_dispatcher(settings, session_factory)
    bot = create_bot(settings, session=fake)
    tg_id = 2200
    async with session_factory() as s:
        u = await mk_user(s, tg_id, Role.COACH, "Coach")
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        await subs.grant_days(s, c.id, 30, Plan.MANUAL)
        await disc.create_code(s, code="BOT25", kind="fixed", value=25_000, max_uses=1)
        await pay.ensure_default_products(s, settings)
        pkg = (await s.execute(select(Product).where(Product.code == "credits_5"))).scalar_one()
        coach_id, pkg_id = c.id, pkg.id
        await s.commit()

    async def send_text(text, uid):
        msg = Message(message_id=uid, date=datetime.now(timezone.utc), chat=Chat(id=tg_id, type="private"),
                      from_user=TgUser(id=tg_id, is_bot=False, first_name="C"), text=text)
        await dp.feed_update(bot, Update(update_id=uid, message=msg))

    async def press(data, uid):
        cb = CallbackQuery(id=f"cb{uid}", from_user=TgUser(id=tg_id, is_bot=False, first_name="C"),
                          chat_instance="ci", data=data,
                          message=Message(message_id=uid, date=datetime.now(timezone.utc),
                                          chat=Chat(id=tg_id, type="private"),
                                          from_user=TgUser(id=bot.id, is_bot=True, first_name="B"), text="x"))
        await dp.feed_update(bot, Update(update_id=uid, callback_query=cb))

    await press(f"sub:pkg:{pkg_id}", 1)
    assert "تسویه‌ی خرید" in fake.sent[-1].text
    await press("chk:d", 2)
    await send_text("bot25", 3)
    assert "تخفیف" in fake.sent[-1].text and "BOT25" in fake.sent[-1].text
    assert "75,000" in fake.sent[-1].text   # 100,000 − 25,000
    await press("chk:ok", 4)
    async with session_factory() as s:
        inv = (await s.execute(select(Invoice).where(Invoice.coach_id == coach_id))).scalars().one()
        assert (inv.amount, inv.original_amount, inv.discount_amount, inv.credits) == (75_000, 100_000, 25_000, 5)
        assert inv.referral_code is None and inv.status == InvoiceStatus.PENDING
        dc = (await s.execute(select(DiscountCode).where(DiscountCode.code == "BOT25"))).scalar_one()
        assert dc.used_count == 0   # فقط پس از تأیید ادمین مصرف می‌شود


# ------------------------------------------------------------------ bot admin discount panel
async def test_admin_discount_bot_menu_creates_code_and_shows_stats(session_factory):
    from datetime import datetime, timezone
    from aiogram.types import CallbackQuery, Chat, Message, Update, User as TgUser
    from app.bot.setup import create_bot, create_dispatcher
    from app.bot.keyboards.menus import A_DISCOUNTS
    from tests.conftest import FakeTelegramSession

    fake = FakeTelegramSession()
    settings = make_settings()
    dp = create_dispatcher(settings, session_factory)
    bot = create_bot(settings, session=fake)

    async def send_text(text, uid):
        msg = Message(message_id=uid, date=datetime.now(timezone.utc), chat=Chat(id=ADMIN_TG, type="private"),
                      from_user=TgUser(id=ADMIN_TG, is_bot=False, first_name="A"), text=text)
        await dp.feed_update(bot, Update(update_id=uid, message=msg))

    async def press(data, uid):
        cb = CallbackQuery(id=f"cb{uid}", from_user=TgUser(id=ADMIN_TG, is_bot=False, first_name="A"),
                          chat_instance="ci", data=data,
                          message=Message(message_id=uid, date=datetime.now(timezone.utc),
                                          chat=Chat(id=ADMIN_TG, type="private"),
                                          from_user=TgUser(id=bot.id, is_bot=True, first_name="B"), text="x"))
        await dp.feed_update(bot, Update(update_id=uid, callback_query=cb))

    await send_text(A_DISCOUNTS, 1)
    assert "کدهای تخفیف" in fake.sent[-1].text
    await press("af:dc:new", 2)
    await send_text("nowruz1405", 3)
    await press("af:dc:kind:percent", 4)
    await send_text("20", 5)
    await send_text("2", 6)
    await send_text("30", 7)
    await press("af:dc:ap:credits", 8)
    assert "NOWRUZ1405" in fake.sent[-1].text and "ساخته شد" in fake.sent[-1].text
    async with session_factory() as s:
        dc = (await s.execute(select(DiscountCode).where(DiscountCode.code == "NOWRUZ1405"))).scalar_one()
        assert (dc.kind, dc.value, dc.max_uses, dc.applies_to, dc.active) == ("percent", 20, 2, "credits", True)
        dc_id = dc.id
    await press(f"af:dd:{dc_id}", 9)
    assert "NOWRUZ1405" in fake.sent[-1].text and "سقف استفاده" in fake.sent[-1].text
    await press(f"af:dt:{dc_id}", 10)
    assert "غیرفعال" in fake.sent[-1].text
    async with session_factory() as s:
        assert (await s.get(DiscountCode, dc_id)).active is False
    await press(f"af:dr:{dc_id}", 11)
    assert "استفاده‌های موفق" in fake.sent[-1].text
