"""منتخب فارسی، ارتقا از v3، سلامت GIF و لینک اشتراک (بدون شبکه‌ی خارجی)."""
import io
from types import SimpleNamespace

import pytest
from PIL import Image
from sqlalchemy import select

from app.database.models import Exercise, Role
from app.handlers import common
from app.services import exercise_service as es, gif, library_service as ls, program_service as ps
from app.services.notification_service import send_exercise_media
from app.services.storage import LocalStorage
from tests.test_core_rules import _ctx, mk_coach, mk_ex, mk_user


def make_gif(frames=8, size=200) -> bytes:
    imgs = [Image.effect_noise((size, size), 40 + i).convert("P") for i in range(frames)]
    out = io.BytesIO()
    imgs[0].save(out, "GIF", save_all=True, append_images=imgs[1:], duration=80, loop=0)
    return out.getvalue()


async def _all(session):
    return (await session.execute(select(Exercise))).scalars().all()


def test_inspect_accepts_complete_and_rejects_truncated():
    for n in (1, 2, 30):
        raw = make_gif(n, 90)
        assert gif.inspect(raw).frames == n
        for cut in (len(raw) - 1, len(raw) // 2, 20):
            assert gif.inspect(raw[:cut]) is None


@pytest.mark.parametrize("frames,size", [(2, 40), (12, 180), (30, 400)])
async def test_http_fetch_reads_whole_body_when_it_arrives_in_pieces(frames, size):
    import asyncio
    from aiohttp import web
    raw = make_gif(frames, size)

    async def handler(request):
        resp = web.StreamResponse()
        await resp.prepare(request)
        for i in range(0, len(raw), 1500):
            await resp.write(raw[i:i + 1500])
            if i < 15000:
                await asyncio.sleep(0.002)
        return resp

    app = web.Application()
    app.router.add_get("/a.gif", handler)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    try:
        port = site._server.sockets[0].getsockname()[1]
        assert await ls.http_fetch(f"http://127.0.0.1:{port}/a.gif") == raw
    finally:
        await runner.cleanup()


async def test_truncated_local_gif_is_never_sent_and_gets_repaired(session, tmp_path):
    store = LocalStorage(tmp_path)
    good = make_gif()
    ex = await mk_ex(session, gif_source_url="https://x.test/a.gif")
    mine = await mk_ex(session, "حرکت من")
    for e in (ex, mine):
        e.gif_path = store.new_path("exercises/gifs", "gif")
        store.write(e.gif_path, good[:len(good) // 3])
    sent = []

    class Bot:
        async def send_animation(self, chat_id, animation, **kw):
            sent.append(animation)

    await send_exercise_media(Bot(), store, 1, ex)
    assert sent == ["https://x.test/a.gif"]
    mine_path = mine.gif_path
    assert await ls.repair_local_gifs(session, store) == (1, 1)
    assert ex.gif_path is None and store.exists(mine_path)      # فایل ادمین پاک نمی‌شود


async def test_curated_library_is_persian_grouped_and_searchable(session):
    await es.seed_global(session)
    await ls.sync_default_library(session)
    active = [e for e in await _all(session) if not e.is_archived]
    assert 145 <= len(active) <= 155
    assert all(es.is_persian(e.name) and e.muscle_group in es.MUSCLE_GROUPS for e in active)
    assert len({e.name for e in active}) == len(active)
    assert {e.muscle_group for e in active} == set(es.MUSCLE_GROUPS)
    for q in ("جلوبازو چكشي", "بالا سینه", "زيربغل", "فیس پول", "کرانچ", "bench press"):
        assert (await es.search(session, query=q))[1] >= 1, q
    assert (await es.search(session, query="ناموجود"))[1] == 0


async def test_upgrade_from_v3_keeps_ids_programs_and_admin_choices(session, tmp_path, monkeypatch):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx, store = _ctx(admin, Role.ADMIN), LocalStorage(tmp_path)
    await es.seed_global(session)
    real = ls.load_curated()
    records, man = ls.load_snapshot()
    # شبیه‌سازی v3: همه فعال، نام‌ها انگلیسی
    monkeypatch.setattr(ls, "load_curated", lambda *a: [])

    async def no_curation(*a):
        return None
    with monkeypatch.context() as m:
        m.setattr(ls, "_apply_curation", no_curation)
        await ls.sync_default_library(session)
    by_name = {e.name: e for e in await _all(session)}
    used_curated = by_name["Barbell front squat"]
    used_other = by_name["Backward jump"]
    disabled = by_name["Air bike"]
    disabled.is_archived = True
    edited = by_name["Archer push up"]
    await es.rename(session, ctx, edited, "شنا کماندار")
    _, coach = await mk_coach(session, 3003)
    prog = await ps.create_draft(session, coach.id, None, "x")
    await ps.add_exercise(session, prog, used_curated)
    await ps.add_exercise(session, prog, used_other)
    ids = [i.exercise_id for i in prog.items]

    monkeypatch.setattr(ls, "load_curated", lambda *a: real)
    await ls.sync_default_library(session)
    await ls.sync_default_library(session)
    assert [i.exercise_id for i in prog.items] == ids
    assert prog.items[0].exercise_name == "اسکات از جلو" and prog.items[1].exercise_name == "Backward jump"
    assert used_other.is_archived and used_other.has_gif
    assert disabled.is_archived and not edited.is_archived and edited.name == "شنا کماندار"

    bank, _ = await es.list_bank(session, ctx)
    assert bank[0].id == used_other.id                      # استفاده‌شده‌ها اول
    assert [e.id for e in (await es.list_disabled(session, ctx))[0]] == [disabled.id]
    with pytest.raises(es.ExerciseError):
        await es.activate_from_bank(session, ctx, used_other, "Sit up")
    await es.activate_from_bank(session, ctx, used_other, "دراز و نشست سه‌چهارم")
    assert prog.items[1].exercise_name == "دراز و نشست سه‌چهارم"
    await es.disable(session, ctx, used_curated)
    await ls.sync_default_library(session)
    assert used_curated.is_archived and not used_other.is_archived
    assert prog.items[0].exercise.has_gif


async def test_new_exercise_needs_persian_name(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx = _ctx(admin, Role.ADMIN)
    with pytest.raises(es.ExerciseError):
        await es.create(session, ctx, "Cable row", "پشت")
    assert (await es.create(session, ctx, "زیربغل TRX", "پشت")).name == "زیربغل TRX"


async def test_share_link_opens_current_exercise_only_for_members(session, tmp_path):
    ex = await mk_ex(session, gif_file_id="OLD")
    out = []

    class Msg:
        chat = SimpleNamespace(id=1)

        async def answer(self, text, **kw):
            out.append(text)

    class Bot:
        async def send_animation(self, chat_id, animation, **kw):
            out.append(animation)

    async def start(role):
        out.clear()

        async def clear():
            pass
        await common.cmd_start(Msg(), SimpleNamespace(args=f"ex_{ex.id}"), SimpleNamespace(clear=clear), session,
                               None, role, SimpleNamespace(is_active=True), None, Bot(), LocalStorage(tmp_path))
        return " ".join(out)

    assert "OLD" in await start(Role.ATHLETE)
    ex.gif_file_id = "NEW"
    assert "NEW" in await start(Role.COACH)
    assert "NEW" not in await start(None)                   # عضو نیست؛ کد اشتباه هم ثبت نمی‌شود
    ex.is_archived = True
    text = await start(Role.ATHLETE)
    assert "دیگر در دسترس نیست" in text and "NEW" not in text
