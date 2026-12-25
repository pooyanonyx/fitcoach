"""HTML offline export is gone from every entry point; PDF, Excel and TXT still work; public plan pages still work."""
import importlib
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import pytest
from aiogram.types import CallbackQuery, Chat, Message, Update
from aiogram.types import User as TgUser
from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy import func, select

from app.bot.setup import create_bot, create_dispatcher
from app.database.models import Coach, Exercise, ExportQuota, Program, User
from app.handlers.exports import export_rows
from app.public_web import create_app
from app.services import plan_links
from app.services.storage import LocalStorage
from tests.conftest import COACH_TG_ID, FakeTelegramSession, make_settings
from tests.test_v4_library_gif_share import make_gif
from tests.test_webapp_api import auth, seed_coach

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = make_settings()


class Recorder(FakeTelegramSession):
    def __init__(self):
        super().__init__()
        self.documents, self.answers = [], []

    async def make_request(self, bot, method, timeout=None):
        name = type(method).__name__
        if name == "SendDocument":
            self.documents.append(method.document.filename)
            return True
        if name == "AnswerCallbackQuery":
            self.answers.append(method.text)
        return await super().make_request(bot, method, timeout)


@pytest.fixture
async def env(session_factory, tmp_path):
    tg = Recorder()
    bot = create_bot(SETTINGS, session=tg)
    storage = LocalStorage(tmp_path)
    async with TestClient(TestServer(create_app(session_factory, storage, bot, SETTINGS))) as client:
        _, ex_id = await seed_coach(session_factory)
        r = await client.post("/api/plans", headers=auth(COACH_TG_ID), json={
            "title": "PP", "sessions": [{"items": [{"id": ex_id, "sets": "3"}]}]})
        assert r.status == 200, await r.text()
        yield client, bot, tg, storage, (await r.json())["id"], ex_id


async def _quota_rows(session_factory):
    async with session_factory() as s:
        return (await s.execute(select(func.count(ExportQuota.id)))).scalar_one()


def test_generator_module_and_buttons_are_gone():
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("app.services.html_export")
    for prefix in ("exp", "at"):
        assert not [b.callback_data for row in export_rows(prefix, 1) for b in row if "html" in b.callback_data]
    js = (ROOT / "app/webapp/app.js").read_text("utf-8")
    assert "'html'" not in js and "TXT و HTML" not in js and "['pdf', 'xlsx', 'txt']" in js


async def test_api_rejects_html_without_spending_quota(env, session_factory):
    client, _, tg, _, pid, _ = env
    r = await client.post(f"/api/plans/{pid}/html", headers=auth(COACH_TG_ID))
    assert r.status == 404
    assert tg.documents == [] and await _quota_rows(session_factory) == 0


@pytest.mark.parametrize("data", ["exp:html:{}", "exp:htmlsend:{}", "at:html:{}"])
async def test_old_bot_buttons_do_nothing(env, session_factory, data):
    _, bot, tg, _, pid, _ = env
    dp = create_dispatcher(SETTINGS, session_factory)
    user = TgUser(id=COACH_TG_ID, is_bot=False, first_name="C")
    message = Message(message_id=1, date=datetime.now(timezone.utc), chat=Chat(id=COACH_TG_ID, type="private"), text="x")
    cb = CallbackQuery(id="1", from_user=user, chat_instance="c", data=data.format(pid), message=message)
    await dp.feed_update(bot, Update(update_id=1, callback_query=cb))
    assert tg.answers == ["این دکمه دیگر معتبر نیست."]
    assert tg.documents == [] and await _quota_rows(session_factory) == 0


@pytest.mark.parametrize("kind", ["pdf", "xlsx", "txt"])
async def test_remaining_formats_still_export(env, session_factory, kind):
    client, _, tg, _, pid, _ = env
    before = len(tg.sent)
    r = await client.post(f"/api/plans/{pid}/{kind}", headers=auth(COACH_TG_ID))
    assert r.status == 200, await r.text()
    if kind == "txt":
        assert len(tg.sent) > before and not tg.documents
    else:
        assert [name.rsplit(".", 1)[1] for name in tg.documents] == [kind]


async def test_public_page_links_media_instead_of_embedding_it(env, session_factory):
    client, _, _, storage, pid, ex_id = env
    gif = make_gif()
    async with session_factory() as s:
        ex = await s.get(Exercise, ex_id)
        ex.gif_path = storage.new_path("exercises/gifs", "gif")
        storage.write(ex.gif_path, gif)
        await s.commit()
    plan_links.base_url = "https://fit.example.com"
    try:
        r = await client.post(f"/api/plans/{pid}/link", headers=auth(COACH_TG_ID))
        path = urlparse((await r.json())["url"]).path
    finally:
        plan_links.base_url = ""

    page = await client.get(path)
    body = await page.text()
    assert page.status == 200 and "data:" not in body and "Content-Disposition" not in page.headers
    assert len(body) < 20_000
    src = re.search(r'<img src="([^"]+)"', body).group(1)
    media_url = path.rsplit("/", 1)[0] + "/" + src
    got = await client.get(media_url)
    assert got.status == 200 and got.content_type == "image/gif" and await got.read() == gif
    part = await client.get(media_url, headers={"Range": "bytes=0-5"})
    assert part.status == 206 and await part.read() == gif[:6]
    assert (await client.get(media_url, headers={"Range": f"bytes={len(gif)}-"})).status == 416
    assert (await client.get("/p/fonts/Vazirmatn-Regular.ttf")).status == 200
    for url in (path + "/m/0", path + "/m/2", "/p/" + "z" * 32 + "/m/1", path + "/download", path + ".html"):
        assert (await client.get(url)).status == 404, url

    async with session_factory() as s:   # blocked coach: page and media disappear
        coach = await s.get(Coach, (await s.get(Program, pid)).coach_id)
        (await s.get(User, coach.user_id)).is_active = False
        await s.commit()
    assert (await client.get(path)).status == 404
    assert (await client.get(media_url)).status == 404
