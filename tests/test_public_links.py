"""لینک عمومی GIF: HTTP واقعی، بدون هیچ احراز هویت تلگرام."""
import re

import pytest
from aiohttp.test_utils import TestClient, TestServer

from app import public_web
from app.database.models import Exercise
from app.services import gif, public_links
from app.services.storage import LocalStorage
from tests.test_v4_library_gif_share import make_gif

BASE = "http://203.0.113.5:8080"


@pytest.fixture(autouse=True)
def enabled(monkeypatch):
    monkeypatch.setattr(public_links, "base_url", BASE)


async def _exercise(session, storage, name="اسکوات <b>", raw=None, ext="gif", **kw):
    ex = Exercise(coach_id=None, name=name, muscle_group="پا", **kw)
    if raw is not None:
        ex.gif_path = storage.new_path("exercises/gifs", ext)
        storage.write(ex.gif_path, raw)
    session.add(ex)
    await session.commit()
    return ex


async def _client(session_factory, storage, fetch=None):
    async def no_network(url):
        raise AssertionError("unexpected download")

    client = TestClient(TestServer(public_web.create_app(session_factory, storage, fetch=fetch or no_network)))
    await client.start_server()
    return client


async def _path(session, ex):
    return (await public_links.link_for(session, ex)).removeprefix(BASE)


@pytest.mark.parametrize("frames,size", [(2, 60), (12, 200), (40, 500)])
async def test_anonymous_visitor_gets_the_exact_animated_file(session, session_factory, tmp_path, frames, size):
    storage, raw = LocalStorage(tmp_path), make_gif(frames, size)
    ex = await _exercise(session, storage, raw=raw)
    path = await _path(session, ex)
    assert re.fullmatch(r"/g/[A-Za-z0-9_-]{22}", path)
    assert await _path(session, ex) == path          # پایدار
    client = await _client(session_factory, storage)
    page = await client.get(path)
    html = await page.text()
    assert page.status == 200 and f'src="{path}/media"' in html
    assert "اسکوات &lt;b&gt;" in html and "<b>" not in html
    got = await client.get(path + "/media")
    body = await got.read()
    assert got.status == 200 and got.content_type == "image/gif" and body == raw
    assert gif.inspect(body).frames == frames
    assert got.headers["X-Content-Type-Options"] == "nosniff" and got.headers["Server"] == "web"
    await client.close()


async def test_nothing_else_is_reachable(session, session_factory, tmp_path):
    storage = LocalStorage(tmp_path)
    ex = await _exercise(session, storage, raw=make_gif())
    path = await _path(session, ex)
    storage.write("receipts/private.gif", make_gif())
    client = await _client(session_factory, storage)
    for url in ("/", "/g", "/g/", f"/g/{ex.id}", f"/g/{'A' * 22}", "/exercises", "/admin", "/storage/receipts/private.gif",
                "/g/..%2F..%2Freceipts%2Fprivate.gif", path + "/media/../../receipts/private.gif", path + "/other"):
        r = await client.get(url)
        assert r.status == 404 and "اسکوات" not in await r.text(), url
    for method in ("post", "put", "delete", "patch"):
        assert (await getattr(client, method)(path)).status == 404
    # حتی مسیر دست‌کاری‌شده در دیتابیس نمی‌تواند فایلی بیرون از پوشه‌ی GIFها را بدهد
    for bad in ("receipts/private.gif", "../secret.gif", "exercises/gifs/../../receipts/private.gif"):
        ex.gif_path = bad
        await session.commit()
        assert (await client.get(path + "/media")).status == 503, bad
    await client.close()


async def test_disable_remove_and_replace(session, session_factory, tmp_path):
    storage = LocalStorage(tmp_path)
    first, second = make_gif(3), make_gif(9)
    ex = await _exercise(session, storage, raw=first)
    path = await _path(session, ex)
    client = await _client(session_factory, storage)
    etag = (await client.get(path + "/media")).headers["ETag"]

    ex.gif_path = storage.new_path("exercises/gifs", "gif")
    storage.write(ex.gif_path, second)
    await session.commit()
    r = await client.get(path + "/media", headers={"If-None-Match": etag})
    assert r.status == 200 and await r.read() == second

    for attr, off, on in (("is_archived", True, False), ("gif_path", None, ex.gif_path)):
        setattr(ex, attr, off)
        await session.commit()
        assert (await client.get(path)).status == 404
        assert (await client.get(path + "/media")).status == 404
        setattr(ex, attr, on)
        await session.commit()
        assert (await client.get(path)).status == 200
    await client.close()


async def test_not_yet_mirrored_gif_is_fetched_once_without_revealing_source(session, session_factory, tmp_path):
    storage, raw, calls = LocalStorage(tmp_path), make_gif(5), []
    ex = await _exercise(session, storage, gif_source_url="https://example.test/secret/0001.gif")
    path = await _path(session, ex)

    async def fetch(url):
        calls.append(url)
        if len(calls) == 1:
            return raw[:50]     # دانلود بریده
        return raw

    client = await _client(session_factory, storage, fetch)
    assert (await client.get(path)).status == 503
    html = await (await client.get(path)).text()
    assert "example.test" not in html
    assert await (await client.get(path + "/media")).read() == raw and len(calls) == 2
    await client.close()


async def test_telegram_animation_stored_as_mp4_loops(session, session_factory, tmp_path):
    storage, raw = LocalStorage(tmp_path), b"\x00\x00\x00\x18ftypmp42" + bytes(500)
    ex = await _exercise(session, storage, raw=raw, ext="mp4")
    path = await _path(session, ex)
    client = await _client(session_factory, storage)
    assert "autoplay loop muted playsinline" in await (await client.get(path)).text()
    part = await client.get(path + "/media", headers={"Range": "bytes=0-9"})    # سافاری
    assert part.status == 206 and part.content_type == "video/mp4" and await part.read() == raw[:10]
    await client.close()


async def test_real_server_starts_and_stops(session, session_factory, tmp_path, monkeypatch, unused_tcp_port=18765):
    import aiohttp
    monkeypatch.setattr(public_links, "base_url", "")
    storage = LocalStorage(tmp_path)
    ex = await _exercise(session, storage, raw=make_gif())
    url = f"http://127.0.0.1:{unused_tcp_port}"
    runner = await public_web.start(url, unused_tcp_port, session_factory, storage)
    try:
        link = await public_links.link_for(session, ex)
        async with aiohttp.ClientSession() as http, http.get(link) as r:
            assert r.status == 200
        with pytest.raises(OSError):
            await public_web.start(url, unused_tcp_port, session_factory, storage)
    finally:
        await public_web.stop(runner)
    assert not public_links.enabled()


async def test_share_button_and_txt_use_the_same_public_link(session, tmp_path):
    from types import SimpleNamespace

    from app.database.models import Role
    from app.handlers import common

    storage, sent = LocalStorage(tmp_path), []
    ex = await _exercise(session, storage, raw=make_gif())

    class Bot:
        async def me(self):
            return SimpleNamespace(username="FitBot")

    async def answer(*a, **kw):
        sent.append(a[0] if a else "")

    cb = SimpleNamespace(data=f"shr:{ex.id}", answer=answer, message=SimpleNamespace(answer=answer))
    await common.share(cb, session, None, Bot())           # غیرعضو نمی‌تواند لینک بسازد
    assert ex.public_token is None
    await common.share(cb, session, Role.COACH, Bot())
    assert f"{BASE}/g/{ex.public_token}" in sent[1] and "start=ex_" not in sent[1]
