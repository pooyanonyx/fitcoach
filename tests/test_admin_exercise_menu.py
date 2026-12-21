"""منوی رسانه‌ی ادمین: چهار نوع مستقل، نبودن KeyError، و جریان نوع → حرکت → فایل/لینک (بدون تلگرام/DB واقعی)."""
import pytest

from app.database.models import Role
from app.handlers.admin import exercises as ax
from app.services import exercise_service as es
from app.services.storage import LocalStorage
from tests.test_core_rules import _ctx, mk_ex, mk_user


class Sink:
    def __init__(self):
        self.calls = []

    async def answer(self, text, reply_markup=None, **kw):
        self.calls.append((text, reply_markup))


def _cbdata(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def _texts(markup):
    return [b.text for row in markup.inline_keyboard for b in row]


def test_maps_cover_every_media_kind():
    for kind in es.KINDS:
        assert kind in ax.ICON and kind in ax.NAME and kind in ax.ADD_TITLE and kind in es.KIND_ICON
    assert set(es.KINDS) == {"gif", "image", "mp4", "url"}
    assert set(es.FILE_KINDS) == set(es.ACCEPTS) == set(es.FOLDER)
    assert ax.ADD_TITLE == {"gif": "افزودن GIF", "mp4": "افزودن MP4", "url": "افزودن لینک ویدئو", "image": "افزودن عکس"}


async def test_detail_renders_all_four_kinds_with_independent_buttons(session, tmp_path):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx, store = _ctx(admin, Role.ADMIN), LocalStorage(tmp_path)
    ex = await mk_ex(session)
    sink = Sink()
    await ax._detail(sink, session, ctx, ex.id, ax.ALL, 0)       # قبلاً: KeyError: 'image'
    text, mk = sink.calls[-1]
    assert all(es.KIND_LABEL[k] in text for k in es.KINDS)
    data = _cbdata(mk)
    for k in es.KINDS:
        assert f"ax:ma:{k}:{ex.id}:{ax.ALL}:0" in data           # افزودن
        assert f"ax:pk:{k}:{ex.id}" not in data                  # هنوز رسانه‌ای نیست → پیش‌نمایش/حذف ندارد
        assert not any(d.startswith(f"ax:md:{k}:") for d in data)
    # همه‌ی چهار نوع را پر کن
    for kind, ext in (("gif", "gif"), ("image", "png"), ("mp4", "mp4")):
        rel = store.new_path(es.FOLDER[kind], ext)
        store.write(rel, b"x")
        await es.set_file(session, store, ctx, ex, kind, path=rel, file_id=None, size=1)
    await es.set_url(session, ctx, ex, "https://x.test/v")
    sink.calls.clear()
    await ax._detail(sink, session, ctx, ex.id, ax.ALL, 0)
    text, mk = sink.calls[-1]
    data, labels = _cbdata(mk), _texts(mk)
    for k in es.KINDS:
        assert f"ax:pk:{k}:{ex.id}" in data and f"ax:md:{k}:{ex.id}:{ax.ALL}:0" in data
    assert sum("جایگزینی" in t for t in labels) == 4
    assert "🖼" in text and "https://x.test/v" in text
    assert all(len(d.encode()) <= 64 for d in data)


async def test_home_has_four_distinct_add_buttons(session):
    sink = Sink()
    await ax._home(sink, session)
    text, mk = sink.calls[-1]
    labels, data = _texts(mk), _cbdata(mk)
    for k in ("gif", "mp4", "url", "image"):
        assert f"➕ {ax.ADD_TITLE[k]}" in labels and f"ax:ap:{k}" in data
    assert "بدون عکس" in text and "بدون MP4" in text


async def test_pick_list_routes_to_upload_prompt_per_kind(session):
    await mk_user(session, 1001, Role.ADMIN)
    ex = await mk_ex(session)
    for k in es.KINDS:
        sink = Sink()
        await ax._pick_list(sink, session, k, ax.ALL, 0)
        text, mk = sink.calls[-1]
        assert ax.ADD_TITLE[k] in text
        assert f"ax:ma:{k}:{ex.id}:{ax.ALL}:0" in _cbdata(mk)
        assert any(t.startswith("➕") for t in _texts(mk))
    # ✅ برای حرکتی که آن نوع را دارد (فقط همان نوع)
    ex.image_file_id = "P"
    sink = Sink()
    await ax._pick_list(sink, session, "image", ax.ALL, 0)
    assert any(t.startswith("✅") for t in _texts(sink.calls[-1][1]))
    sink = Sink()
    await ax._pick_list(sink, session, "gif", ax.ALL, 0)
    assert any(t.startswith("➕") for t in _texts(sink.calls[-1][1]))


async def test_prompt_exists_for_each_kind(session):
    ex = await mk_ex(session)
    for k in es.KINDS:
        sink = Sink()
        await ax._prompt_media(sink, ex, k, queue=False, left=None, g=ax.ALL, page=0)
        assert sink.calls and "ax:x:" in _cbdata(sink.calls[-1][1])[0]


async def test_stats_and_queue_cover_all_kinds(session):
    await mk_user(session, 1001, Role.ADMIN)
    ex = await mk_ex(session)
    st = await es.stats(session)
    assert all(st[f"no_{k}"] == 1 for k in ("gif", "url", "mp4", "image"))
    for k in es.KINDS:
        assert (await es.next_missing(session, k)).id == ex.id
