"""لینک عمومی GIF یک حرکت: دیپ‌لینک تلگرام (مسیر وب قدیمی /g/ وجود ندارد) و راه‌اندازی وب‌سرور."""
import re

import aiohttp
import pytest
from aiohttp.test_utils import TestClient, TestServer

from app import public_web
from app.database.models import Coach, Exercise, Role, User
from app.services import plan_links, public_links
from app.services.storage import LocalStorage


async def _exercise(session, **kw):
    ex = Exercise(name="اسکوات", muscle_group="پا", **{"gif_file_id": "F1", "coach_id": None, **kw})
    session.add(ex)
    await session.commit()
    return ex


async def test_link_is_random_stable_and_resolves(session):
    ex = await _exercise(session)
    link = await public_links.link_for(session, ex, "FitBot")
    assert re.fullmatch(r"https://t\.me/FitBot\?start=g_[A-Za-z0-9_-]{22}", link)
    assert await public_links.link_for(session, ex, "FitBot") == link
    assert (await public_links.find(session, ex.public_token)).id == ex.id
    assert await public_links.find(session, "A" * 22) is None


@pytest.mark.parametrize("change", [{"is_archived": True}, {"gif_file_id": None}, {"coach_id": "coach"}])
async def test_unshareable_exercise_does_not_resolve(session, change):
    ex = await _exercise(session)
    await public_links.link_for(session, ex, "FitBot")
    if change.get("coach_id") == "coach":
        user = User(telegram_id=5, role=Role.COACH)
        session.add(user)
        await session.flush()
        coach = Coach(user_id=user.id)
        session.add(coach)
        await session.flush()
        change = {"coach_id": coach.id}
    for key, value in change.items():
        setattr(ex, key, value)
    await session.commit()
    assert await public_links.find(session, ex.public_token) is None


async def test_web_server_exposes_no_exercise_routes(session, session_factory, tmp_path):
    ex = await _exercise(session)
    await public_links.link_for(session, ex, "FitBot")
    app = public_web.create_app(session_factory, LocalStorage(tmp_path))
    async with TestClient(TestServer(app)) as client:
        for url in ("/", "/g/", f"/g/{ex.public_token}", f"/g/{ex.public_token}/media", "/exercises", "/storage"):
            assert (await client.get(url)).status == 404, url


async def test_real_server_starts_and_stops(session_factory, tmp_path):
    storage, port = LocalStorage(tmp_path), 18765
    runner = await public_web.start(f"http://127.0.0.1:{port}", port, session_factory, storage)
    try:
        assert plan_links.base_url == f"http://127.0.0.1:{port}"
        async with aiohttp.ClientSession() as http, http.get(plan_links.base_url + "/p/" + "A" * 32) as r:
            assert r.status == 404
        with pytest.raises(OSError):
            await public_web.start("http://x", port, session_factory, storage)
    finally:
        await public_web.stop(runner)
    assert not plan_links.base_url
