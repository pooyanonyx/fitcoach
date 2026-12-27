"""Admin messaging (broadcast + private by code) and simplified Send Plan flow."""
import pytest
from aiohttp import FormData
from aiogram.exceptions import TelegramForbiddenError, TelegramRetryAfter
from aiogram.methods import SendMessage, SendPhoto
from aiogram.types import BufferedInputFile, CallbackQuery, Chat, Message, PhotoSize, Update, User as TgUser
from sqlalchemy import select

from app.bot.setup import create_bot, create_dispatcher
from app.database.models import ActivityEvent, AuditLog, Coach, Plan, Program, Role, User
from app.services import admin_message_service as amsg, plan_links, program_service as ps, subscription_service as subs
from tests.conftest import ADMIN_TG_ID, COACH_TG_ID, STRANGER_TG_ID, TINY_JPEG, FakeTelegramSession, make_settings
from tests.test_webapp_api import SETTINGS, auth, client, seed_coach  # noqa: F401


async def _send(dp, bot, tg_id, text, uid=1):
    from datetime import datetime, timezone
    msg = Message(message_id=uid, date=datetime.now(timezone.utc), chat=Chat(id=tg_id, type="private"),
                  from_user=TgUser(id=tg_id, is_bot=False, first_name="T"), text=text)
    await dp.feed_update(bot, Update(update_id=uid, message=msg))


async def _send_photo(dp, bot, tg_id, caption, uid=50):
    from datetime import datetime, timezone
    msg = Message(message_id=uid, date=datetime.now(timezone.utc), chat=Chat(id=tg_id, type="private"),
                  from_user=TgUser(id=tg_id, is_bot=False, first_name="T"), caption=caption,
                  photo=[PhotoSize(file_id="uploaded_photo", file_unique_id="uniq", width=10, height=10, file_size=100)])
    await dp.feed_update(bot, Update(update_id=uid, message=msg))


async def _tap(dp, bot, tg_id, data, uid=100):
    from datetime import datetime, timezone
    msg = Message(message_id=uid, date=datetime.now(timezone.utc), chat=Chat(id=tg_id, type="private"),
                  from_user=TgUser(id=tg_id, is_bot=False, first_name="T"), text="x")
    cb = CallbackQuery(id=str(uid), from_user=TgUser(id=tg_id, is_bot=False, first_name="T"),
                       chat_instance="c", data=data, message=msg)
    await dp.feed_update(bot, Update(update_id=uid, callback_query=cb))


async def _seed_users(session_factory, count=3):
    async with session_factory() as s:
        users = []
        for i in range(count):
            u = User(telegram_id=5001 + i, role=Role.ATHLETE, full_name=f"User {i}",
                     personal_code=f"CODE{i:04d}", username=f"u{i}")
            s.add(u)
            users.append(u)
        await s.commit()
        return [(u.id, u.telegram_id, u.personal_code) for u in users]


# ---------------- service ----------------
class _FlakyBot:
    def __init__(self):
        self.calls = []

    async def send_message(self, chat_id, text, parse_mode=None):
        self.calls.append(chat_id)
        if chat_id == 5002 and self.calls.count(5002) == 1:
            raise TelegramRetryAfter(method=SendMessage(chat_id=chat_id, text=text), message="Too Many Requests", retry_after=1)
        if chat_id == 5003:
            raise TelegramForbiddenError(method=SendMessage(chat_id=chat_id, text=text), message="Forbidden")
        return True


async def test_broadcast_rate_limit_blocked_failures_and_duplicate_guard(session_factory, monkeypatch):
    users = await _seed_users(session_factory, 3)
    async with session_factory() as s:
        admin = User(telegram_id=9500, role=Role.ADMIN, full_name="Admin")
        s.add(admin)
        await s.commit()
        admin_id = admin.id
    sleeps = []

    async def fake_sleep(sec):
        sleeps.append(sec)
    monkeypatch.setattr(amsg.asyncio, "sleep", fake_sleep)
    bot = _FlakyBot()
    async with session_factory() as s:
        # Only the three seeded users + admin exist.
        r1 = await amsg.broadcast(bot, s, "متن تست همگانی", request_id="req-1", actor_user_id=admin_id,
                                  actor_telegram_id=9500)
        await s.commit()
        assert r1["total"] == 4 and r1["sent"] == 3 and r1["failed"] == 0 and r1["blocked"] == 1
        assert any(f["code"] == "CODE0002" for f in r1["failures"])
        assert bot.calls.count(5002) == 2          # retried after RetryAfter
        assert any(s >= 1.2 for s in sleeps)       # waited for the rate limit window
        assert any(ev.event_type == "admin.broadcast" for ev in (await s.execute(select(ActivityEvent))).scalars())
        assert any(a.action == "admin.broadcast" for a in (await s.execute(select(AuditLog))).scalars())

        # Same request id: replayed result, no new sends.
        before = len(bot.calls)
        replay = await amsg.broadcast(bot, s, "متن تست همگانی", request_id="req-1", actor_user_id=admin_id,
                                      actor_telegram_id=9500)
        assert replay["duplicate"] is True and len(bot.calls) == before

        # Same text, new request id, right away: rejected to prevent accidental duplicate broadcasts.
        with pytest.raises(amsg.MessageError):
            await amsg.broadcast(bot, s, "متن تست همگانی", request_id="req-2", actor_user_id=admin_id,
                                 actor_telegram_id=9500, gap=0)
        assert len(bot.calls) == before
    assert users


async def test_text_validation(session_factory):
    with pytest.raises(amsg.MessageError):
        amsg.clean_text("   ")
    with pytest.raises(amsg.MessageError):
        amsg.clean_text("x" * (amsg.MAX_TEXT + 1))
    assert amsg.clean_text(" سلام ") == "سلام"


# ---------------- Mini App API ----------------
async def test_api_messages_admin_only_and_flows(client, session_factory):
    coach_id, _ = await seed_coach(session_factory)
    users = await _seed_users(session_factory, 2)
    uid, tg_id, code = users[0]
    admin = auth(ADMIN_TG_ID, first_name="Admin")

    # Regular coach and anonymous users never reach the messaging APIs.
    for path in ("/api/admin/messages", f"/api/admin/messages/user?code={code}"):
        assert (await client.get(path)).status == 401
        assert (await client.get(path, headers=auth(COACH_TG_ID, first_name="Coach"))).status == 403
    for path in ("/api/admin/messages/broadcast", "/api/admin/messages/private"):
        assert (await client.post(path, headers=auth(COACH_TG_ID, first_name="Coach"), json={"text": "x"})).status == 403

    summary = await (await client.get("/api/admin/messages", headers=admin)).json()
    assert summary["users"] >= 4

    r = await client.get("/api/admin/messages/user?code=" + code.lower(), headers=admin)
    assert r.status == 200, await r.text()
    found = await r.json()
    assert found["found"] and found["user"]["user_id"] == uid and found["user"]["personal_code"] == code
    assert found["user"]["name"] == "User 0" and found["user"]["role_label"] == "ورزشکار"

    r = await client.get("/api/admin/messages/user?code=NOPE0000", headers=admin)
    assert r.status == 200 and (await r.json())["found"] is False

    # Private message: recipient is returned, message reaches only that chat, and audit is written.
    r = await client.post("/api/admin/messages/private", headers=admin,
                          json={"code": code, "text": "سلام خصوصی", "request_id": "p-1"})
    assert r.status == 200, await r.text()
    pr = await r.json()
    assert pr["ok"] and pr["recipient"]["user_id"] == uid and pr["duplicate"] is False
    replay = await (await client.post("/api/admin/messages/private", headers=admin,
                                      json={"user_id": uid, "text": "سلام خصوصی", "request_id": "p-1"})).json()
    assert replay["duplicate"] is True

    # Broadcast: summary counts, replay by request id, and duplicate text guard.
    r = await client.post("/api/admin/messages/broadcast", headers=admin,
                          json={"text": "پیام همگانی تست", "request_id": "b-1"})
    assert r.status == 200, await r.text()
    b = await r.json()
    assert b["total"] == summary["users"] and b["sent"] >= 3 and b["duplicate"] is False
    assert (await client.post("/api/admin/messages/broadcast", headers=admin,
                              json={"text": "پیام همگانی تست", "request_id": "b-2"})).status == 400
    replay_b = await (await client.post("/api/admin/messages/broadcast", headers=admin,
                                        json={"text": "پیام همگانی تست", "request_id": "b-1"})).json()
    assert replay_b["duplicate"] is True
    assert (await client.post("/api/admin/messages/broadcast", headers=admin,
                              json={"text": "", "request_id": "b-3"})).status == 400
    assert (await client.post("/api/admin/messages/private", headers=admin,
                              json={"code": "NOPE0000", "text": "hi"})).status == 400
    async with session_factory() as s:
        actions = {a.action for a in (await s.execute(select(AuditLog))).scalars()}
        assert "admin.broadcast" in actions and "admin.message_private" in actions


# ---------------- Telegram bot ----------------
@pytest.fixture
def bot_env(session_factory):
    fake = FakeTelegramSession()
    settings = make_settings()
    return create_dispatcher(settings, session_factory), create_bot(settings, session=fake), fake


async def test_bot_admin_broadcast_and_private_flows(bot_env, session_factory):
    dp, bot, fake = bot_env
    users = await _seed_users(session_factory, 2)
    uid, tg_id, code = users[0]

    # Menu button is inside the existing admin reports submenu.
    from app.handlers.navigation import _submenu_rows
    rows = _submenu_rows("reports")
    assert any("adm:msg" in str(b.callback_data) for row in rows[1] for b in row)

    # Non-admin cannot open the messaging screen or handlers.
    await _tap(dp, bot, STRANGER_TG_ID, "adm:msg")
    assert not any(getattr(m, "text", "") and "پیام‌ها به کاربران" in (getattr(m, "text", "") or "")
                   for m in fake.sent)

    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg", uid=1)
    assert "پیام‌ها به کاربران" in fake.sent[-1].text
    assert "adm:msg:b" in fake.sent[-1].reply_markup.model_dump_json()

    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:b", uid=2)
    assert "متن پیام را بنویسید" in fake.sent[-1].text
    await _send(dp, bot, ADMIN_TG_ID, "سلام به همه", uid=3)
    assert "تأیید ارسال همگانی" in fake.sent[-1].text
    assert "adm:msg:go" in fake.sent[-1].reply_markup.model_dump_json()

    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:go", uid=4)
    assert "نتیجه‌ی ارسال همگانی" in fake.sent[-1].text and "ارسال‌شده" in fake.sent[-1].text
    sent = [m for m in fake.sent if isinstance(m, SendMessage) and m.text == "سلام به همه"]
    assert {m.chat_id for m in sent} >= {tg_id, users[1][1], ADMIN_TG_ID}
    assert all(m.parse_mode is None for m in sent)

    # Re-tapping the old confirmation button after state clear does not send again.
    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:go", uid=5)
    assert len([m for m in fake.sent if isinstance(m, SendMessage) and m.text == "سلام به همه"]) == len(sent)

    # Private message by personal code, recipient shown before sending.
    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:p", uid=6)
    await _send(dp, bot, ADMIN_TG_ID, "NOPE0000", uid=7)
    assert "پیدا نشد" in fake.sent[-1].text
    await _send(dp, bot, ADMIN_TG_ID, code, uid=8)
    assert "User 0" in fake.sent[-1].text and code in fake.sent[-1].text
    await _send(dp, bot, ADMIN_TG_ID, "پیام خصوصی تست", uid=9)
    assert "تأیید پیام خصوصی" in fake.sent[-1].text and code in fake.sent[-1].text
    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:pg", uid=10)
    assert "نتیجه‌ی پیام خصوصی" in fake.sent[-1].text and "ارسال شد" in fake.sent[-1].text
    private = [m for m in fake.sent if isinstance(m, SendMessage) and m.text == "پیام خصوصی تست"]
    assert [m.chat_id for m in private] == [tg_id]


async def test_bot_send_plan_single_confirm_and_reuses_link(bot_env, session_factory):
    dp, bot, fake = bot_env
    plan_links.base_url = "https://fit.example.com"
    try:
        async with session_factory() as s:
            u = User(telegram_id=COACH_TG_ID, role=Role.COACH, full_name="Coach")
            s.add(u)
            await s.flush()
            c = Coach(user_id=u.id)
            s.add(c)
            await s.flush()
            await subs.grant_days(s, c.id, 30, Plan.MANUAL)
            p = await ps.create_draft(s, c.id, None, "برنامه تست")
            from app.utils.dates import utcnow
            p.confirmed_at = utcnow()
            await s.commit()
            pid = p.id

        await _tap(dp, bot, COACH_TG_ID, f"lnk:menu:{pid}", uid=20)
        menu = fake.sent[-1]
        assert "ارسال برنامه" in menu.text and "برای ورزشکار ارسال شود" in menu.text
        assert f"lnk:ok:{pid}" in menu.reply_markup.model_dump_json()
        assert "lnk:ok" in menu.reply_markup.model_dump_json()

        await _tap(dp, bot, COACH_TG_ID, f"lnk:ok:{pid}", uid=21)
        first = fake.sent[-1]
        assert "ارسال برنامه" in first.text and "https://fit.example.com/p/" in first.text
        assert "فعال تا" in first.text
        markup = first.reply_markup.model_dump_json()
        assert "t.me/share/url" in markup and "copy_text" in markup and "lnk:off" in markup
        async with session_factory() as s:
            row = await s.get(Program, pid)
            first_token = row.share_token
            assert first_token
        url = first.text.split("\n")[1]
        assert first_token in url

        # Second Send Plan uses the same confirm + reuses the same valid link.
        await _tap(dp, bot, COACH_TG_ID, f"lnk:menu:{pid}", uid=22)
        await _tap(dp, bot, COACH_TG_ID, f"lnk:ok:{pid}", uid=23)
        second = fake.sent[-1]
        assert second.text.split("\n")[1] == url
        async with session_factory() as s:
            row = await s.get(Program, pid)
            assert row.share_token == first_token
    finally:
        plan_links.base_url = ""


# ---------------- image messages ----------------
class _PhotoBot:
    def __init__(self, blocked=()):
        self.calls = []
        self.blocked = set(blocked)

    async def send_photo(self, chat_id, photo, caption=None, parse_mode=None):
        if chat_id in self.blocked:
            raise TelegramForbiddenError(method=SendPhoto(chat_id=chat_id, photo="x"), message="Forbidden")
        self.calls.append({"chat_id": chat_id, "photo": photo, "caption": caption, "parse_mode": parse_mode})

        class P:
            file_id = "FID_1"

        class M:
            photo = [P()]
        return M()


async def test_image_validation_and_image_broadcast_reuses_file_id(session_factory):
    # Real format signatures pass; other data fails.
    assert amsg.prepare_image(TINY_JPEG)[1] == "jpg"
    assert amsg.prepare_image(b"\x89PNG\r\n\x1a\n" + b"0" * 8)[1] == "png"
    assert amsg.prepare_image(b"RIFF" + b"0" * 4 + b"WEBP" + b"0" * 8)[1] == "webp"
    with pytest.raises(amsg.MessageError):
        amsg.prepare_image(b"not an image")
    with pytest.raises(amsg.MessageError):
        amsg.prepare_image(b"\xff\xd8\xff" + b"0" * (amsg.MAX_IMAGE + 1))
    with pytest.raises(amsg.MessageError):
        amsg.clean_content("", None)                 # neither text nor image
    with pytest.raises(amsg.MessageError):
        amsg.clean_content("x" * (amsg.MAX_CAPTION + 1), TINY_JPEG)
    assert amsg.clean_content("", TINY_JPEG)[0] == ""   # image only

    async with session_factory() as s:
        for i, tg in enumerate((6001, 6002, 6003)):
            s.add(User(telegram_id=tg, role=Role.ATHLETE, full_name=f"Img {i}", personal_code=f"IMG{i:04d}"))
        await s.commit()
        bot = _PhotoBot(blocked={6001})
        res = await amsg.broadcast(bot, s, "کپشن عکس", image=TINY_JPEG, request_id="img-1",
                                   actor_user_id=None, actor_telegram_id=ADMIN_TG_ID, gap=0)
        await s.commit()
        assert res["media"] == "photo" and res["total"] == 3 and res["sent"] == 2 and res["blocked"] == 1
        assert [c["chat_id"] for c in bot.calls] == [6002, 6003]
        assert isinstance(bot.calls[0]["photo"], BufferedInputFile)
        assert bot.calls[1]["photo"] == "FID_1"        # later recipients reuse the uploaded file id
        assert all(c["caption"] == "کپشن عکس" and c["parse_mode"] is None for c in bot.calls)

        # Same image + caption, new request id, right away: duplicate guard blocks it.
        before = len(bot.calls)
        with pytest.raises(amsg.MessageError):
            await amsg.broadcast(bot, s, "کپشن عکس", image=TINY_JPEG, request_id="img-2", gap=0)
        assert len(bot.calls) == before

        # Image-only private message keeps an empty caption.
        target = (await s.execute(select(User).where(User.telegram_id == 6002))).scalar_one()
        pr = await amsg.send_private(bot, s, target, "", image=TINY_JPEG, request_id="img-p1")
        assert pr["ok"] and pr["media"] == "photo"
        assert bot.calls[-1]["chat_id"] == 6002 and bot.calls[-1]["caption"] is None


async def test_api_multipart_image_messages_need_no_storage(client, session_factory, tmp_path):
    _, _ = await seed_coach(session_factory)
    users = await _seed_users(session_factory, 1)
    uid, _, code = users[0]
    admin = auth(ADMIN_TG_ID, first_name="Admin")

    form = FormData()
    form.add_field("code", code)
    form.add_field("text", "کپشن API")
    form.add_field("request_id", "api-img-p1")
    form.add_field("image", TINY_JPEG, filename="photo.jpg", content_type="image/jpeg")
    r = await client.post("/api/admin/messages/private", headers=admin, data=form)
    assert r.status == 200, await r.text()
    data = await r.json()
    assert data["ok"] and data["media"] == "photo" and data["recipient"]["user_id"] == uid

    # Image only is accepted; bad image data and long captions are rejected.
    form = FormData()
    form.add_field("code", code)
    form.add_field("text", "")
    form.add_field("request_id", "api-img-p2")
    form.add_field("image", TINY_JPEG, filename="photo.jpg", content_type="image/jpeg")
    r = await client.post("/api/admin/messages/private", headers=admin, data=form)
    assert r.status == 200, await r.text()
    assert (await r.json())["ok"] is True

    bad = FormData()
    bad.add_field("code", code)
    bad.add_field("text", "x")
    bad.add_field("image", b"not an image", filename="a.jpg", content_type="image/jpeg")
    assert (await client.post("/api/admin/messages/private", headers=admin, data=bad)).status == 400

    long_cap = FormData()
    long_cap.add_field("code", code)
    long_cap.add_field("text", "x" * 1025)
    long_cap.add_field("image", TINY_JPEG, filename="a.jpg", content_type="image/jpeg")
    assert (await client.post("/api/admin/messages/private", headers=admin, data=long_cap)).status == 400

    form = FormData()
    form.add_field("text", "تصویر همگانی")
    form.add_field("request_id", "api-img-b1")
    form.add_field("image", TINY_JPEG, filename="photo.jpg", content_type="image/jpeg")
    r = await client.post("/api/admin/messages/broadcast", headers=admin, data=form)
    assert r.status == 200, await r.text()
    b = await r.json()
    assert b["media"] == "photo" and b["sent"] >= 2 and b["duplicate"] is False

    # Replaying the same request id does not send the broadcast again.
    form2 = FormData()
    form2.add_field("text", "تصویر همگانی")
    form2.add_field("request_id", "api-img-b1")
    form2.add_field("image", TINY_JPEG, filename="photo.jpg", content_type="image/jpeg")
    replay = await (await client.post("/api/admin/messages/broadcast", headers=admin, data=form2)).json()
    assert replay["duplicate"] is True

    # Photos stay in memory: nothing is saved in storage.
    assert [p for p in tmp_path.rglob("*") if p.is_file()] == []


async def test_bot_image_flows_show_preview_and_send_photo(bot_env, session_factory):
    dp, bot, fake = bot_env
    users = await _seed_users(session_factory, 2)
    uid, tg_id, code = users[0]

    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:b", uid=30)
    await _send_photo(dp, bot, ADMIN_TG_ID, "سلام عکس", uid=31)
    preview = [m for m in fake.sent if isinstance(m, SendPhoto)]
    assert preview and preview[-1].chat_id == ADMIN_TG_ID and preview[-1].caption == "سلام عکس"
    assert "تأیید ارسال تصویر همگانی" in fake.sent[-1].text and "سلام عکس" in fake.sent[-1].text
    assert "adm:msg:go" in fake.sent[-1].reply_markup.model_dump_json()

    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:go", uid=32)
    assert "نتیجه‌ی ارسال همگانی" in fake.sent[-1].text and "تصویر" in fake.sent[-1].text
    user_photos = [m for m in fake.sent if isinstance(m, SendPhoto) and m.caption == "سلام عکس"
                   and m.chat_id in {tg_id, users[1][1]}]
    assert {m.chat_id for m in user_photos} == {tg_id, users[1][1]}
    assert all(m.parse_mode is None for m in user_photos)

    # Private image-only message: recipient is shown; caption stays empty.
    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:p", uid=33)
    await _send(dp, bot, ADMIN_TG_ID, code, uid=34)
    await _send_photo(dp, bot, ADMIN_TG_ID, None, uid=35)
    assert "تأیید پیام تصویری" in fake.sent[-1].text and "User 0" in fake.sent[-1].text and code in fake.sent[-1].text
    await _tap(dp, bot, ADMIN_TG_ID, "adm:msg:pg", uid=36)
    assert "نتیجه‌ی پیام خصوصی" in fake.sent[-1].text and "ارسال شد" in fake.sent[-1].text
    private_photos = [m for m in fake.sent if isinstance(m, SendPhoto) and m.chat_id == tg_id and m.caption is None]
    assert len(private_photos) == 1
