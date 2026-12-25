"""Regression tests for the backend reliability audit.

Concurrency tests need real, separate connections: a file database for SQLite, or the database
named in TEST_DATABASE_URL (PostgreSQL).
"""
import asyncio
import io
import os
import shutil
from datetime import timedelta

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy import delete, func, select

from app.bot.setup import create_bot
from app.database.base import Base
from app.database.connection import create_engine, create_session_factory
from app.database.models import (
    Coach, CreditEntry, Exercise, Invoice, InvoiceStatus, Plan, Product, Referral, Role, Subscription, Ticket, User, Wallet,
    WalletTransaction,
)
from app.public_web import create_app
from app.services import (
    code_service, credit_service, export_service as ex_svc, payment_service as pay, plan_links,
    referral_service as refs, settings_service as cfg, subscription_service as subs, ticket_service,
    user_service, wallet_service as wallet,
)
from app.services.storage import LocalStorage
from app.utils.dates import TEHRAN, as_utc, utcnow
from tests.conftest import ADMIN_TG_ID, COACH_TG_ID, FakeTelegramSession, make_settings
from tests.test_webapp_api import auth

SETTINGS = make_settings()


class DocSession(FakeTelegramSession):
    """Also accepts file uploads, and can be slowed down to widen race windows."""

    def __init__(self, delay: float = 0.0):
        super().__init__()
        self.documents = []
        self.delay = delay

    async def make_request(self, bot, method, timeout=None):
        if type(method).__name__ == "SendDocument":
            await asyncio.sleep(self.delay)
            self.documents.append(method)
            return True
        return await super().make_request(bot, method, timeout)


@pytest_asyncio.fixture
async def cfactory(tmp_path):
    url = os.environ.get(
        "TEST_DATABASE_URL") or f"sqlite+aiosqlite:///{tmp_path}/c.db"
    engine = create_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    factory = create_session_factory(engine)
    async with factory() as s:
        await cfg.set_value(s, "card_number", "6037997000000000")
        await pay.ensure_default_products(s)
        await s.commit()
    yield factory
    await engine.dispose()


async def make_coach(factory, tg=COACH_TG_ID, days=30):
    async with factory() as s:
        u = User(telegram_id=tg, role=Role.COACH, full_name=f"Coach{tg}")
        s.add(u)
        await s.flush()
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        if days:
            await subs.grant_days(s, c.id, days, Plan.MANUAL)
        await credit_service.add(s, c.id, 5, "admin")
        ex = (await s.execute(select(Exercise).limit(1))).scalar_one_or_none()
        if ex is None:
            ex = Exercise(coach_id=None, name="اسکات", muscle_group="پا")
            s.add(ex)
        await s.commit()
        return c.id, ex.id


@pytest_asyncio.fixture
async def api(cfactory, tmp_path):
    tg = DocSession(delay=0.3)
    app = create_app(cfactory, LocalStorage(tmp_path / "files"),
                     create_bot(SETTINGS, session=tg), SETTINGS)
    async with TestClient(TestServer(app)) as c:
        c.tg = tg
        yield c


async def make_plan(api, ex_id, title="PP", tg=COACH_TG_ID, **extra):
    r = await api.post("/api/plans", headers=auth(tg), json={
        "title": title, "sessions": [{"items": [{"id": ex_id, "sets": "3"}]}], **extra})
    assert r.status == 200, await r.text()
    return (await r.json())["id"]


# ---------------- exports ----------------
async def test_second_export_of_the_day_is_a_clear_client_error(api, cfactory):
    _, ex = await make_coach(cfactory)
    pid = await make_plan(api, ex)
    assert (await api.post(f"/api/plans/{pid}/pdf", headers=auth(COACH_TG_ID))).status == 200
    r = await api.post(f"/api/plans/{pid}/xlsx", headers=auth(COACH_TG_ID))
    assert r.status == 400 and "سهمیه" in (await r.json())["error"]


async def test_concurrent_exports_deliver_exactly_one_file(api, cfactory):
    _, ex = await make_coach(cfactory)
    pid = await make_plan(api, ex)
    rs = await asyncio.gather(*[api.post(f"/api/plans/{pid}/pdf", headers=auth(COACH_TG_ID)) for _ in range(3)])
    assert sorted(r.status for r in rs) == [200, 400, 400]
    assert len(api.tg.documents) == 1


def _view(**kw):
    item = ex_svc.ItemView(kw.pop("name", "Squat"), 3, kw.pop(
        "reps", "10"), 60, kw.pop("item_notes", None))
    base = dict(title="P", coach_name="C", athlete_name=None,
                date="1405/01/01", notes=None, items=[item])
    base.update(kw)
    return ex_svc.ProgramView(**base)


def test_xlsx_user_text_is_never_a_formula_and_control_characters_do_not_crash():
    from openpyxl import load_workbook
    evil = '=HYPERLINK("http://evil.example","x")'
    data = ex_svc.build_xlsx(_view(title=evil, coach_name=evil, athlete_name=evil, notes="a\x0bb\x00c",
                                   name=evil, reps="=1+1", item_notes=evil, athlete_details=evil))
    ws = load_workbook(io.BytesIO(data)).active
    assert not [c.coordinate for row in ws.iter_rows()
                for c in row if c.data_type == "f"]
    assert ws["A1"].value == evil


def test_pdf_survives_the_longest_allowed_texts():
    long = "توضیحات بسیار طولانی " * 60
    v = _view(title="ع" * 120, notes=long[:1000],
              athlete_details=long[:1000], item_notes=long[:500], name="ح" * 120)
    assert ex_svc.build_pdf(v).startswith(b"%PDF")
    v = _view(item_notes="x\n" * 250, notes="y\n" * 500)
    assert ex_svc.build_pdf(v).startswith(b"%PDF")


# ---------------- input validation ----------------
@pytest.mark.parametrize("path", ["/api/invoices", "/api/checkout/quote", "/api/referral/apply",
                                  "/api/referral/activate", "/api/profile", "/api/plans"])
async def test_non_object_json_is_rejected_not_a_server_error(api, cfactory, path):
    await make_coach(cfactory)
    for body in (b"[1]", b"5", b"null", b"{bad"):
        r = await api.post(path, headers=auth(COACH_TG_ID) | {"Content-Type": "application/json"}, data=body)
        assert r.status == 400, (path, body, r.status)


async def test_huge_numbers_are_rejected_not_a_server_error(api, cfactory):
    cid, _ = await make_coach(cfactory)
    admin = auth(ADMIN_TG_ID)
    for url in (f"/api/admin/coaches/{cid}",):
        r = await api.post(url, headers=admin, json={"type": "wallet", "value": 10**30, "reason": "test"})
        assert r.status == 400, r.status
    assert (await api.get("/api/plans/99999999999999999999", headers=auth(COACH_TG_ID))).status in (400, 404)


# ---------------- dashboard ----------------
async def test_revenue_today_includes_a_payment_just_after_tehran_midnight(api, cfactory, monkeypatch):
    cid, _ = await make_coach(cfactory)
    midnight = utcnow().astimezone(TEHRAN).replace(
        hour=0, minute=0, second=0, microsecond=0)
    async with cfactory() as s:
        for when, amount in ((midnight + timedelta(seconds=1), 700), (midnight - timedelta(seconds=1), 11)):
            s.add(Invoice(coach_id=cid, plan=Plan.MONTHLY, amount=amount, status=InvoiceStatus.APPROVED,
                          expires_at=utcnow(), reviewed_at=as_utc(when).astimezone(midnight.utcoffset() and __import__("datetime").timezone.utc)))
        await s.commit()
    r = await api.get("/api/admin/dashboard", headers=auth(ADMIN_TG_ID))
    assert (await r.json())["finance"]["revenue_today"] == 700


# ---------------- concurrency ----------------
async def test_concurrent_first_requests_create_one_user(cfactory):
    async def go():
        async with cfactory() as s:
            u = await user_service.get_or_create_user(s, telegram_id=555, full_name="n", username="u",
                                                      admin_ids=frozenset())
            await s.commit()
            return u.id
    assert len(set(await asyncio.gather(*[go() for _ in range(6)]))) == 1


async def test_concurrent_invoices_leave_one_open_and_debit_wallet_once(cfactory):
    cid, _ = await make_coach(cfactory)
    async with cfactory() as s:
        await wallet.apply(s, cid, 100_000, "admin_adjust")
        await s.commit()

    async def go():
        async with cfactory() as s:
            try:
                await pay.create_invoice(s, SETTINGS, cid, Plan.MONTHLY)
                await s.commit()
            except (pay.PaymentError, wallet.WalletError):
                await s.rollback()
    await asyncio.gather(*[go() for _ in range(4)])
    async with cfactory() as s:
        open_ = (await s.execute(select(Invoice).where(Invoice.status == InvoiceStatus.PENDING))).scalars().all()
        assert len(open_) == 1
        assert await wallet.balance(s, cid) == 100_000 - open_[0].wallet_used


async def test_concurrent_grants_never_lose_paid_days(cfactory):
    cid, _ = await make_coach(cfactory, days=0)

    async def go():
        async with cfactory() as s:
            await subs.grant_days(s, cid, 30, Plan.MANUAL)
            await asyncio.sleep(0.2)
            await s.commit()
    await asyncio.gather(go(), go(), go())
    async with cfactory() as s:
        assert subs.days_left(await subs.active_until(s, cid)) == 90


async def test_one_user_cannot_redeem_two_codes_at_once(cfactory):
    cid, _ = await make_coach(cfactory)
    async with cfactory() as s:
        admin = User(telegram_id=ADMIN_TG_ID, role=Role.ADMIN)
        guest = User(telegram_id=777, role=None)
        s.add_all([admin, guest])
        await s.flush()
        a = await code_service.create_code(s, kind=code_service.CodeKind.COACH_ACTIVATION, created_by_user_id=admin.id)
        b = await code_service.create_code(s, kind=code_service.CodeKind.ATHLETE_INVITE,
                                           created_by_user_id=admin.id, coach_id=cid)
        await s.commit()
        uid = guest.id

    async def go(code):
        async with cfactory() as s:
            u = await s.get(User, uid)
            try:
                await code_service.redeem(s, u, code, admin_ids=frozenset({ADMIN_TG_ID}))
                await asyncio.sleep(0.2)
                await s.commit()
                return True
            except Exception as exc:  # noqa: BLE001
                await s.rollback()
                if not isinstance(exc, code_service.CodeError):
                    raise
                return False
    assert sorted(await asyncio.gather(go(a), go(b))) == [False, True]


async def test_concurrent_support_messages_share_one_ticket(cfactory):
    async with cfactory() as s:
        u = User(telegram_id=888)
        s.add(u)
        await s.commit()
        uid = u.id

    async def go():
        async with cfactory() as s:
            t = await ticket_service.get_or_open(s, uid)
            await ticket_service.add_message(s, t, uid, "hi")
            await asyncio.sleep(0.1)
            await s.commit()
            return t.id
    assert len(set(await asyncio.gather(go(), go(), go()))) == 1


async def test_concurrent_referrals_get_distinct_reward_tiers(cfactory):
    ref_cid, _ = await make_coach(cfactory, tg=1)
    async with cfactory() as s:
        code = await refs.get_or_create_code(s, await s.get(Coach, ref_cid))
        await s.commit()
    invoices = []
    for tg in (21, 22):
        cid, _ = await make_coach(cfactory, tg=tg, days=0)
        async with cfactory() as s:
            inv = await pay.create_invoice(s, SETTINGS, cid, Plan.MONTHLY, referral_code=code)
            await pay.submit_receipt(s, inv, file_id="f", path=None, file_hash=None)
            await s.commit()
            invoices.append(inv.id)

    async def go(iid):
        async with cfactory() as s:
            await pay.approve(s, iid, None)
            await asyncio.sleep(0.1)
            await s.commit()
    await asyncio.gather(*[go(i) for i in invoices])
    async with cfactory() as s:
        rewards = sorted((await s.execute(select(Referral.reward_amount))).scalars())
    assert rewards == [100_000, 150_000]


# ---------------- public links ----------------
async def test_blocked_coachs_public_link_is_unavailable(api, cfactory):
    cid, ex = await make_coach(cfactory)
    pid = await make_plan(api, ex)
    plan_links.base_url = "https://fit.example.com"
    try:
        url = (await (await api.post(f"/api/plans/{pid}/link", headers=auth(COACH_TG_ID))).json())["url"]
        path = url.removeprefix("https://fit.example.com")
        assert (await api.get(path)).status == 200
        async with cfactory() as s:
            (await s.get(Coach, cid)).user.is_active = False
            await s.commit()
        assert (await api.get(path)).status == 404
    finally:
        plan_links.base_url = ""


# ---------------- files ----------------
async def test_replacing_or_deleting_media_keeps_old_file_if_transaction_rolls_back(cfactory, tmp_path):
    from app.security.authorization import AuthContext
    from app.services import exercise_service as es
    store = LocalStorage(tmp_path / "m")
    ctx = AuthContext(telegram_id=ADMIN_TG_ID, user_id=None, role=Role.ADMIN)
    old = store.new_path("exercises/gifs", "gif")
    store.write(old, b"old")
    async with cfactory() as s:
        ex = Exercise(coach_id=None, name="x", muscle_group="پا", gif_path=old)
        s.add(ex)
        await s.commit()
        eid = ex.id
    for op in ("replace", "clear", "delete"):
        async with cfactory() as s:
            ex = await s.get(Exercise, eid)
            if op == "replace":
                await es.set_file(s, store, ctx, ex, "gif", path="exercises/gifs/new.gif", file_id=None, size=1)
            elif op == "clear":
                await es.clear_kind(s, store, ctx, ex, "gif")
            else:
                await es.delete_exercise(s, store, ctx, ex)
            await s.rollback()
        assert store.exists(old), op
    async with cfactory() as s:
        await es.clear_kind(s, store, ctx, await s.get(Exercise, eid), "gif")
        await s.commit()
    assert not store.exists(old)


# ---------------- notifications and cleanup ----------------
async def test_reminder_is_not_sent_when_its_flag_cannot_be_saved(cfactory, monkeypatch):
    from app.services import scheduler
    coach_id, _ = await make_coach(cfactory, days=2)
    tg = DocSession()
    bot = create_bot(SETTINGS, session=tg)

    async with cfactory() as s:
        async def fail():
            raise RuntimeError("database unavailable")

        monkeypatch.setattr(s, "commit", fail)
        with pytest.raises(RuntimeError):
            await scheduler._subscription_reminders(bot, s, SETTINGS, None, utcnow())
    assert tg.sent == []
    async with cfactory() as s:
        await scheduler._subscription_reminders(bot, s, SETTINGS, None, utcnow())
        await scheduler._subscription_reminders(bot, s, SETTINGS, None, utcnow())
    assert len(tg.sent) == 1


@pytest.mark.parametrize("path,text", [("receipts/a.jpg", None), (None, "ref 123")])
async def test_receipt_review_without_telegram_file_id_never_sends_an_empty_document(path, text):
    from types import SimpleNamespace

    from aiogram.exceptions import TelegramBadRequest

    from app.services import payment_notify

    calls = []

    class Bot:
        async def send_message(self, *a, **kw):
            calls.append("message")
            raise TelegramBadRequest(method=None, message="chat not found")

        async def send_document(self, *a, **kw):
            calls.append("document")

    inv = SimpleNamespace(id=1, coach=SimpleNamespace(user=SimpleNamespace(full_name="n", username=None, telegram_id=1)),
                          is_simulated=False, product_id=None, product=None, plan=Plan.MONTHLY, wallet_used=0,
                          original_amount=None, amount=1, card_number=None, receipt_sent_at=utcnow(),
                          receipt_text=text, receipt_file_id=None, receipt_path=path)
    assert await payment_notify.send_review(Bot(), 1, inv) is False
    assert calls == ["message"]


async def test_demo_cleanup_revokes_unused_athlete_invites(cfactory, tmp_path):
    from app.database.models import ActivationCode, CodeKind, CodeStatus
    from app.services import cleanup_service

    coach_id, _ = await make_coach(cfactory, days=0)
    async with cfactory() as s:
        coach = await s.get(Coach, coach_id)
        coach.demo_expires_at = utcnow() - timedelta(minutes=1)
        s.add(ActivationCode(code_hash="h" * 64, hint="abcd", kind=CodeKind.ATHLETE_INVITE,
                             created_by_user_id=coach.user_id, coach_id=coach_id))
        await s.commit()
    async with cfactory() as s:
        done = await cleanup_service.purge_expired_demos(s, LocalStorage(tmp_path / "d"))
        await s.commit()
    assert [c for c, _ in done] == [coach_id]
    async with cfactory() as s:
        code = (await s.execute(select(ActivationCode))).scalar_one()
        assert code.status == CodeStatus.REVOKED and code.revoked_at is not None


async def test_reversing_an_invoice_does_not_deadlock_with_a_new_purchase(cfactory):
    coach_id, _ = await make_coach(cfactory)
    async with cfactory() as s:
        await wallet.apply(s, coach_id, 500_000, "admin_adjust")
        product = (await s.execute(select(Product).where(Product.code == "sub_monthly"))).scalar_one()
        product.price = 1_000_000
        inv = await pay.create_invoice(s, SETTINGS, coach_id, product_id=product.id)
        await pay.submit_receipt(s, inv, file_id=None, path=None, file_hash=None, text="ref")
        await pay.approve(s, inv.id, None)
        await wallet.apply(s, coach_id, 500_000, "admin_adjust")
        await s.commit()
        invoice_id, product_id = inv.id, product.id

    async def reverse():
        async with cfactory() as s:
            await pay.reverse_invoice(s, invoice_id, None, "x")
            await s.commit()

    async def buy():
        async with cfactory() as s:
            await pay.create_invoice(s, SETTINGS, coach_id, product_id=product_id)
            await s.commit()

    await asyncio.gather(reverse(), buy())
    async with cfactory() as s:
        assert (await s.get(Invoice, invoice_id)).status == InvoiceStatus.REFUNDED


async def test_public_page_uses_the_real_type_of_a_remote_media_fallback(cfactory, tmp_path, monkeypatch):
    from app.services import library_service, plan_page

    calls = []

    async def dead(url):
        calls.append(url)
        raise OSError("host down")

    storage = LocalStorage(tmp_path / "m")
    path = storage.new_path("exercises/videos", "mp4")
    storage.write(path, b"\x00\x00\x00\x18ftypmp42" + bytes(64))
    ex = Exercise(id=1, coach_id=None, name="x", muscle_group="y", video_path=path,
                  gif_source_url="https://example.test/a.gif")
    monkeypatch.setattr(plan_page.load_media, "__defaults__", (dead,))
    plan_page._cache.clear()
    assert await plan_page.media_kind(ex, storage, None) == "mp4"
    assert (await plan_page.load_media(ex, storage, None)).kind == "mp4"
    assert len(calls) == 1      # second read comes from the cache


# ---------------- duplicate actions, admin role, public rate limit ----------------
def _tap(data, user_id, message_id=1):
    from datetime import datetime, timezone

    from aiogram.types import CallbackQuery, Chat, Message, Update
    from aiogram.types import User as TgUser

    message = Message(message_id=message_id, date=datetime.now(timezone.utc),
                      chat=Chat(id=user_id, type="private"), text="x")
    return Update(update_id=message_id, callback_query=CallbackQuery(
        id=str(message_id), from_user=TgUser(id=user_id, is_bot=False, first_name="A"),
        chat_instance="c", data=data, message=message))


async def test_double_tap_on_admin_grant_applies_once(cfactory):
    from app.bot.setup import create_dispatcher

    coach_id, _ = await make_coach(cfactory, days=0)
    async with cfactory() as s:
        user_id = (await s.get(Coach, coach_id)).user_id
    bot = create_bot(SETTINGS, session=DocSession())
    dp = create_dispatcher(SETTINGS, cfactory)
    admin = next(iter(SETTINGS.admin_ids))
    tap = _tap(f"au:go:days:30:MANUAL:{user_id}", admin)
    await asyncio.gather(dp.feed_update(bot, tap), dp.feed_update(bot, tap))
    async with cfactory() as s:
        left = as_utc(await subs.active_until(s, coach_id)) - utcnow()
    assert timedelta(days=29) < left <= timedelta(days=30)


async def test_coach_toggle_button_is_idempotent(cfactory):
    from app.bot.setup import create_dispatcher

    coach_id, _ = await make_coach(cfactory)
    bot = create_bot(SETTINGS, session=DocSession())
    admin = next(iter(SETTINGS.admin_ids))
    for message_id in (1, 2):      # دو پیام جدا با همان دکمه‌ی «غیرفعال‌سازی»
        await create_dispatcher(SETTINGS, cfactory).feed_update(bot, _tap(f"adm:ct:{coach_id}:0:0", admin, message_id))
    async with cfactory() as s:
        assert (await s.get(Coach, coach_id)).user.is_active is False


async def test_concurrent_identical_admin_requests_apply_once(api, cfactory):
    coach_id, _ = await make_coach(cfactory)
    admin = auth(next(iter(SETTINGS.admin_ids)))
    body = {"type": "credits", "value": 5}
    async with cfactory() as s:
        before = await credit_service.balance(s, coach_id)
    got = await asyncio.gather(*[api.post(f"/api/admin/coaches/{coach_id}", headers=admin, json=body)
                                 for _ in range(2)])
    assert sorted(r.status for r in got) == [200, 409]
    async with cfactory() as s:
        assert await credit_service.balance(s, coach_id) == before + 5
    # بعد از پایان درخواست، تکرار عمدی مجاز است
    assert (await api.post(f"/api/admin/coaches/{coach_id}", headers=admin, json=body)).status == 200


async def test_late_retry_of_a_plan_save_does_not_charge_again(api, cfactory, monkeypatch):
    from app.webapp import api as api_module

    coach_id, ex_id = await make_coach(cfactory)
    body = {"title": "PP", "request_id": "r-1",
            "sessions": [{"items": [{"id": ex_id}]}]}
    first = await api.post("/api/plans", headers=auth(COACH_TG_ID), json=body)
    real_now = api_module.utcnow
    monkeypatch.setattr(api_module, "utcnow",
                        lambda: real_now() + timedelta(minutes=10))
    again = await api.post("/api/plans", headers=auth(COACH_TG_ID), json=body)
    assert first.status == again.status == 200
    assert (await first.json())["id"] == (await again.json())["id"]


async def test_concurrent_discount_creation_is_a_clean_error(cfactory):
    from app.services import discount_service

    async def create():
        async with cfactory() as s:
            try:
                await discount_service.create_code(s, code="SAVE10", kind="percent", value=10)
                await s.commit()
                return "ok"
            except discount_service.DiscountError:
                return "duplicate"

    assert sorted(await asyncio.gather(create(), create())) == ["duplicate", "ok"]


@pytest.mark.parametrize("subscribed,expected", [(True, Role.COACH), (False, None)])
async def test_removed_admin_gets_back_the_role_shown_by_their_data(cfactory, subscribed, expected):
    from app.services import user_service

    coach_id, _ = await make_coach(cfactory, days=30 if subscribed else 0)
    async with cfactory() as s:
        if not subscribed:   # ردیف مربیِ خالی: نه اشتراک، نه اعتبار، نه فاکتور تأییدشده
            await s.execute(delete(CreditEntry).where(CreditEntry.coach_id == coach_id))
            await s.commit()
        tg = (await s.get(Coach, coach_id)).user.telegram_id
    for admins in (frozenset({tg}), frozenset()):
        async with cfactory() as s:
            user = await user_service.get_or_create_user(s, telegram_id=tg, full_name="C", username=None,
                                                         admin_ids=admins)
            await s.commit()
    assert user.role == expected


def test_public_rate_limit_is_per_client_and_never_shared_behind_an_unknown_proxy():
    from types import SimpleNamespace

    from aiohttp import web

    from app.public_web import rate_limiter

    def request(remote, forwarded=None):
        return SimpleNamespace(remote=remote, headers={"X-Forwarded-For": forwarded} if forwarded else {})

    allow = rate_limiter(limit=2)
    for _ in range(2):
        allow(request("8.8.8.8"))
    with pytest.raises(web.HTTPTooManyRequests):
        # سرآیند جعلی سقف کاربر مستقیم را دور نمی‌زند
        allow(request("8.8.8.8", "1.1.1.1"))
    allow(request("9.9.9.9"))
    for _ in range(2):
        allow(request("127.0.0.1", "5.5.5.5, 7.7.7.7"))
    with pytest.raises(web.HTTPTooManyRequests):
        allow(request("127.0.0.1", "6.6.6.6, 7.7.7.7"))
    for _ in range(50):
        # NAT داکر: کاربر قابل تشخیص نیست
        allow(request("172.17.0.1"))


async def test_export_build_does_not_block_the_event_loop(monkeypatch):
    import time as clock

    from app.services import export_service

    monkeypatch.setattr(export_service, "build_pdf",
                        lambda v: (clock.sleep(0.3), b"x")[1])
    ticks = 0

    async def tick():
        nonlocal ticks
        while True:
            await asyncio.sleep(0.01)
            ticks += 1

    task = asyncio.create_task(tick())
    assert await export_service.build_file("pdf", None) == b"x"
    task.cancel()
    assert ticks > 5


@pytest.mark.skipif(not (os.getenv("TEST_DATABASE_URL") and shutil.which("pg_dump")),
                    reason="needs PostgreSQL and pg_dump")
def test_postgres_pre_migration_backup_writes_a_restorable_file(tmp_path):
    import subprocess

    from app.database import migration_guard

    dest = migration_guard.backup_postgres_database(
        os.environ["TEST_DATABASE_URL"], tmp_path)
    assert dest and dest.stat().st_size > 0
    listing = subprocess.run(
        ["pg_restore", "-l", str(dest)], capture_output=True, text=True, check=True)
    assert "Archive created at" in listing.stdout


async def test_admin_media_upload_still_reads_its_multipart_body(api, cfactory):
    import aiohttp

    from tests.test_v4_library_gif_share import make_gif

    _, ex_id = await make_coach(cfactory)
    form = aiohttp.FormData()
    form.add_field("file", make_gif(), filename="a.gif",
                   content_type="image/gif")
    r = await api.post(f"/api/admin/exercises/{ex_id}/media/gif",
                       headers=auth(next(iter(SETTINGS.admin_ids))), data=form)
    assert r.status == 200, await r.text()
    async with cfactory() as s:
        assert (await s.get(Exercise, ex_id)).gif_path


@pytest.mark.parametrize("button,expected_days", [("adm:cg:{}:30:0", 30)])
async def test_double_tap_on_coach_card_grant_applies_once(cfactory, button, expected_days):
    from app.bot.setup import create_dispatcher

    coach_id, _ = await make_coach(cfactory, days=0)
    bot = create_bot(SETTINGS, session=DocSession())
    dp = create_dispatcher(SETTINGS, cfactory)
    tap = _tap(button.format(coach_id), next(iter(SETTINGS.admin_ids)))
    await asyncio.gather(dp.feed_update(bot, tap), dp.feed_update(bot, tap))
    async with cfactory() as s:
        left = as_utc(await subs.active_until(s, coach_id)) - utcnow()
    assert timedelta(days=expected_days -
                     1) < left <= timedelta(days=expected_days)


async def test_removed_admin_with_only_credits_stays_a_coach(cfactory):
    from app.services import user_service

    coach_id, _ = await make_coach(cfactory, days=0)
    async with cfactory() as s:
        await credit_service.add(s, coach_id, 5, "admin")
        tg = (await s.get(Coach, coach_id)).user.telegram_id
        await s.commit()
    for admins in (frozenset({tg}), frozenset()):
        async with cfactory() as s:
            user = await user_service.get_or_create_user(s, telegram_id=tg, full_name="C", username=None,
                                                         admin_ids=admins)
            await s.commit()
    assert user.role == Role.COACH
