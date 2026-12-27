"""کتابخانه‌ی پیش‌فرض حرکات: snapshot، همگام‌سازی امن، حفاظت از تغییرات ادمین، GIF و فیلتر/جستجو (بدون شبکه)."""
import hashlib

import pytest
from sqlalchemy import func, select

from app.database.models import Exercise, Role
from app.handlers import library as coach_lib
from app.handlers.admin import exercises as ax
from app.services import exercise_service as es, library_service as ls, program_service as ps
from app.services.notification_service import send_exercise_media
from app.services.storage import LocalStorage
from tests.test_admin_exercise_menu import Sink, _cbdata, _texts
from tests.test_core_rules import _ctx, mk_coach, mk_ex, mk_user

GIF = bytes.fromhex("47494638396101000100800000000000ffffff2c00000000010001000002024401003b")


@pytest.fixture(autouse=True)
def _curate_test_records(monkeypatch):
    """رکوردهای ساختگیِ تست هم جزو منتخب حساب می‌شوند تا رفتار همگام‌سازی سنجیده شود."""
    extra = [{"id": "AAA1", "group": "سینه", "name": "Cable fly", "aliases": ""}] + \
        [{"id": f"X{i}", "group": "شکم", "name": f"Move {i}", "aliases": ""} for i in range(4)]
    real = ls.load_curated()
    monkeypatch.setattr(ls, "load_curated", lambda *a: real + extra)


@pytest.fixture(scope="module")
def snap():
    return ls.load_snapshot()


async def _count(session):
    return (await session.execute(select(func.count()).select_from(Exercise))).scalar_one()


async def _by_src(session, rid):
    return (await session.execute(select(Exercise).where(Exercise.source_id == rid))).scalar_one()


def _mini(manifest, **over):
    rec = {"id": "AAA1", "name": "cable fly", "gif": "AAA1.gif", "targetMuscles": ["pectorals"],
           "secondaryMuscles": ["delts"], "bodyParts": ["chest"], "equipment": ["cable"],
           "instructions": ["Step:1 Stand tall.", "Step:2 Pull."]}
    rec.update(over)
    return [rec], manifest


# ---------------- snapshot ----------------
def test_snapshot_is_intact_and_mappings_are_complete(snap):
    records, man = snap
    raw = (ls.DATA_DIR / "exercises.json").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == man["sha256"] and man["count"] == 1112 and len(records) == 1312
    assert man["gif_base_url"].startswith("https://raw.githubusercontent.com/") and man["commit"] in man["gif_base_url"]
    assert len({r["id"] for r in records}) == len(records)
    targets = {t for r in records for t in r["targetMuscles"]}
    assert targets <= set(ls.GROUP_MAP), targets - set(ls.GROUP_MAP)           # هیچ حرکتی به «کل بدن» نمی‌افتد
    assert set(ls.GROUP_MAP.values()) <= set(es.MUSCLE_GROUPS)
    assert {k for r in records for k in r["equipment"]} <= set(es.EQUIPMENT_FA)
    fa = ls._fa_overlay(records)
    assert set(ls.SEED_MATCH) <= set(fa.values()) and len(set(fa.values())) == len(fa)   # تطبیق‌های پایه همه پیدا می‌شوند
    assert not any("Ð" in ls.clean_name(r["name"]) or "Â" in ls.clean_name(r["name"]) for r in records)
    assert ls.clean_name("sled 45Ð²Â° leg press") == "sled 45° leg press"


async def test_sync_creates_everything_and_is_idempotent(session):
    r1 = await ls.sync_default_library(session)
    assert r1.created == 1312 and r1.errors == []
    n = await _count(session)
    r2 = await ls.sync_default_library(session)
    assert (r2.created, r2.adopted, r2.updated) == (0, 0, 0) and r2.unchanged == 1312
    assert await _count(session) == n == 1421
    rows, total = await es.search(session, limit=3)
    assert total == 450 and len(rows) == 3


async def test_existing_seed_exercises_are_adopted_not_duplicated(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    squat = await mk_ex(session, "اسکات", "پا")
    _, coach = await mk_coach(session, 3003)
    prog = await ps.create_draft(session, coach.id, None, "x")
    await ps.add_exercise(session, prog, squat)
    old_id = squat.id
    rep = await ls.sync_default_library(session)
    assert rep.adopted == 1 and rep.created == 1311
    assert squat.id == old_id and squat.name == "اسکات" and squat.source == "exdb"
    assert squat.name_en == "barbell full squat" and squat.equipment == "|barbell|" and squat.has_gif
    assert prog.items[0].exercise_id == old_id                               # ارجاع برنامه سالم
    assert (await session.execute(select(func.count()).select_from(Exercise).where(
        func.lower(Exercise.name) == "barbell full squat"))).scalar_one() == 0   # نسخه‌ی انگلیسیِ تکراری نیست


async def test_admin_own_gif_wins_on_adoption(session):
    store_gif = await mk_ex(session, "پشت پا ویژه", "پا", gif_file_id="MINE")
    # حرکت دستی با نام انگلیسیِ برابر با upstream
    ex = await mk_ex(session, "Push-up", "سینه", gif_file_id="MINE2")
    await ls.sync_default_library(session)
    assert ex.source == "exdb" and ex.gif_source_url is None and "gif" in ex.customized_fields
    assert ex.gif_file_id == "MINE2" and store_gif.source is None


# ---------------- حفاظت از تغییرات ادمین ----------------
async def test_admin_customizations_survive_upstream_updates(session, tmp_path):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx, store = _ctx(admin, Role.ADMIN), LocalStorage(tmp_path)
    recs, man = _mini({"gif_base_url": "https://g.test/c1/gifs/"})
    await ls.sync_default_library(session, recs, man)
    ex = await _by_src(session, "AAA1")
    assert ex.name == "Cable fly" and ex.muscle_group == "سینه" and ex.gif_source_url == "https://g.test/c1/gifs/AAA1.gif"
    # ادمین: نام، گروه، GIF، MP4 و آموزش را شخصی می‌کند
    await es.rename(session, ctx, ex, "فلای سیم‌کش")
    await es.set_group(session, ctx, ex, "سرشانه")
    rel = store.new_path("exercises/gifs", "gif")
    store.write(rel, GIF)
    await es.set_file(session, store, ctx, ex, "gif", path=rel, file_id=None, size=len(GIF))
    rel2 = store.new_path("exercises/videos", "mp4")
    store.write(rel2, b"x")
    await es.set_file(session, store, ctx, ex, "mp4", path=rel2, file_id=None, size=1)
    await es.set_instructions(session, ctx, ex, "1. مرحله‌ی من\n2. دوم")
    assert ex.customized_fields == {"name", "group", "gif", "instructions"} and ex.gif_source_url is None
    # upstream همه‌چیز را عوض می‌کند
    recs2, man2 = _mini({"gif_base_url": "https://g.test/c2/gifs/"}, name="cable fly NEW", gif="AAA1-v2.gif",
                        targetMuscles=["biceps"], equipment=["cable", "rope"], instructions=["Step:1 New."])
    rep = await ls.sync_default_library(session, recs2, man2)
    assert rep.updated == 1 and rep.protected >= 4
    assert ex.name == "فلای سیم‌کش" and ex.muscle_group == "سرشانه"                  # محفوظ
    assert ex.gif_path == rel and ex.gif_source_url is None and store.exists(rel)   # GIF ادمین
    assert ex.instructions == "مرحله‌ی من\nدوم" and ex.has_mp4 and store.exists(rel2)
    assert ex.equipment == "|cable|rope|" and ex.name_en == "cable fly NEW"          # فیلد دست‌نخورده به‌روز شد


async def test_uncustomized_rows_follow_upstream_and_gif_change_resets_mirror(session, tmp_path):
    store = LocalStorage(tmp_path)
    recs, man = _mini({"gif_base_url": "https://g.test/c1/gifs/"})
    await ls.sync_default_library(session, recs, man)
    ex = await _by_src(session, "AAA1")
    ex.gif_path, ex.gif_size = "exercises/gifs/local.gif", 9
    recs2, man2 = _mini({"gif_base_url": "https://g.test/c2/gifs/"})             # فقط commit عوض شد
    await ls.sync_default_library(session, recs2, man2)
    assert ex.gif_source_url == "https://g.test/c2/gifs/AAA1.gif" and ex.gif_path == "exercises/gifs/local.gif"
    recs3, man3 = _mini({"gif_base_url": "https://g.test/c3/gifs/"}, gif="AAA1-new.gif")   # خودِ فایل عوض شد
    await ls.sync_default_library(session, recs3, man3)
    assert ex.gif_path is None and ex.gif_source_url.endswith("AAA1-new.gif")


async def test_disabled_stays_disabled_and_restore_keeps_media(session, tmp_path):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx, store = _ctx(admin, Role.ADMIN), LocalStorage(tmp_path)
    recs, man = _mini({"gif_base_url": "https://g.test/c1/gifs/"})
    await ls.sync_default_library(session, recs, man)
    ex = await _by_src(session, "AAA1")
    rel = store.new_path("exercises/images", "png")
    store.write(rel, b"\x89PNG\r\n\x1a\n")
    await es.set_file(session, store, ctx, ex, "image", path=rel, file_id=None, size=8)
    assert await es.delete_exercise(session, store, ctx, ex) == "disabled"
    assert ex.is_archived and store.exists(rel) and ex.has_image                  # رسانه‌ی ادمین پاک نشد
    rep = await ls.sync_default_library(session, recs, man)
    assert rep.created == 0 and ex.is_archived and await _count(session) == 110     # دوباره ساخته/فعال نشد
    assert ex.id not in [e.id for e in (await es.search(session, limit=50))[0]]                                   # مربی نمی‌بیند
    assert await es.get_central(session, ex.id) is None
    rows, total = await es.list_disabled(session, ctx)
    assert total == 1
    ex.name = "فلای سیم‌کش"
    await es.restore(session, ctx, await es.get_disabled(session, ctx, ex.id))
    assert (await es.search(session))[1] == 110 and ex.has_image


async def test_deliberate_gif_removal_sticks(session, tmp_path):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx, store = _ctx(admin, Role.ADMIN), LocalStorage(tmp_path)
    recs, man = _mini({"gif_base_url": "https://g.test/c1/gifs/"})
    await ls.sync_default_library(session, recs, man)
    ex = await _by_src(session, "AAA1")
    await es.clear_kind(session, store, ctx, ex, "gif")
    assert not ex.has_gif and ex.gif_source_url is None
    await ls.sync_default_library(session, recs, man)
    assert not ex.has_gif                                                          # برنگشت
    calls = []

    async def fetch(url):
        calls.append(url)
        return GIF
    assert await ls.mirror_batch(session, store, fetch) == (0, 0, 0) and not calls


async def test_upstream_removal_never_deletes(session):
    recs, man = _mini({"gif_base_url": "https://g.test/c1/gifs/"})
    await ls.sync_default_library(session, recs, man)
    ex = await _by_src(session, "AAA1")
    rep = await ls.sync_default_library(session, [], man)
    assert rep.orphaned == 1 and ex.is_archived is False and await _count(session) == 110


# ---------------- جستجو و فیلتر ----------------
async def test_search_filters_equipment_group_and_names(session):
    await ls.sync_default_library(session)
    _, total = await es.search(session, equipment="dumbbell")
    assert 20 < total < 45
    rows, t2 = await es.search(session, equipment="dumbbell", group="سینه")
    assert 0 < t2 < total and all("|dumbbell|" in e.equipment and e.muscle_group == "سینه" for e in rows)
    assert (await es.search(session, query="BENCH PRESS"))[1] >= 5               # انگلیسی، بی‌توجه به حروف
    assert (await es.search(session, query="بارفیکس"))[1] >= 5                    # فارسی
    assert (await es.search(session, equipment="tire"))[1] == 0


def test_equipment_pack_roundtrip_and_text():
    assert es.equipment_pack(["barbell", "dumbbell", "nope"]) == "|dumbbell|barbell|"
    assert es.equipment_pack([]) is None
    ex = Exercise(name="x", muscle_group="پا", equipment="|dumbbell|barbell|")
    assert es.equipment_list(ex) == ["dumbbell", "barbell"] and es.equipment_text(ex) == "دمبل، هالتر"
    assert es.normalize_instructions("Step:1 a\nStep:2 b\n\n3) c") == "a\nb\nc"


# ---------------- GIF محلی و ارسال ----------------
async def test_mirror_stores_local_files_and_skips_bad_or_replaced(session, tmp_path):
    store = LocalStorage(tmp_path)
    recs = [{"id": f"X{i}", "name": f"move {i}", "gif": f"X{i}.gif", "targetMuscles": ["abs"], "secondaryMuscles": [],
             "bodyParts": [], "equipment": ["body weight"], "instructions": ["Step:1 a"]} for i in range(4)]
    await ls.sync_default_library(session, recs, {"gif_base_url": "https://g.test/gifs/"})
    replaced = await _by_src(session, "X2")

    async def fetch(url):
        if url.endswith("X1.gif"):
            raise RuntimeError("net down")
        if url.endswith("X3.gif"):
            return b"<html>not a gif</html>"
        if url.endswith("X2.gif"):                     # ادمین وسط دانلود GIF را عوض می‌کند
            replaced.gif_file_id, replaced.gif_source_url = "ADMIN", None
            await session.flush()
        return GIF

    ok, bad, _ = await ls.mirror_batch(session, store, fetch)
    assert (ok, bad) == (1, 2)
    x0 = await _by_src(session, "X0")
    assert store.exists(x0.gif_path) and x0.gif_size == len(GIF)
    assert replaced.gif_path is None and replaced.gif_file_id == "ADMIN"           # بازنویسی نشد
    assert await ls.mirror_status(session) == (1, 3)   # X0 محلی؛ X1/X3 هنوز از آدرس؛ X2 دیگر پیش‌فرض نیست


class FakeBot:
    def __init__(self):
        self.calls = []

    async def send_animation(self, chat_id, animation, caption=None, reply_markup=None):
        self.calls.append(("animation", animation))

    async def send_message(self, chat_id, text, reply_markup=None):
        self.calls.append(("message", text))


async def test_gif_not_yet_mirrored_is_sent_by_url(session, tmp_path):
    recs, man = _mini({"gif_base_url": "https://g.test/c1/gifs/"})
    await ls.sync_default_library(session, recs, man)
    ex = await _by_src(session, "AAA1")
    bot = FakeBot()
    assert await send_exercise_media(bot, LocalStorage(tmp_path), 1, ex)
    assert bot.calls == [("animation", "https://g.test/c1/gifs/AAA1.gif")]


# ---------------- رابط کاربری ----------------
async def test_coach_library_ui_applies_equipment_filter(session):
    await ls.sync_default_library(session)
    sink = Sink()
    await coach_lib._list(sink, session, coach_lib.ALL, 0, eq="wheel roller")
    text, mk = sink.calls[-1]
    assert "چرخ شکم" in text and "(1)" in text and "lib:e" in _cbdata(mk)
    sink = Sink()
    await coach_lib._home(sink, "dumbbell")
    text, mk = sink.calls[-1]
    assert "دمبل" in text and "lib:ec" in _cbdata(mk)
    sink = Sink()
    await coach_lib._home(sink, None)
    assert "lib:ec" not in _cbdata(sink.calls[-1][1]) and "lib:e" in _cbdata(sink.calls[-1][1])


async def test_admin_detail_shows_provenance_and_disable_label(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx = _ctx(admin, Role.ADMIN)
    recs, man = _mini({"gif_base_url": "https://g.test/c1/gifs/"})
    await ls.sync_default_library(session, recs, man)
    ex = await _by_src(session, "AAA1")
    await es.toggle_equipment(session, ctx, ex, "rope")
    sink = Sink()
    await ax._detail(sink, session, ctx, ex.id, ax.ALL, 0)
    text, mk = sink.calls[-1]
    assert "کتابخانه‌ی پیش‌فرض" in text and "سیم‌کش، طناب" in text and "2 مرحله" in text and "تجهیزات" in text
    assert "⛔ غیرفعال‌سازی" in _texts(mk) and f"ax:eq:{ex.id}:{ax.ALL}:0" in _cbdata(mk)
    assert all(len(d.encode()) <= 64 for d in _cbdata(mk))
    manual = await mk_ex(session, "حرکت دستی")
    sink = Sink()
    await ax._detail(sink, session, ctx, manual.id, ax.ALL, 0)
    assert "🗑 حذف حرکت" in _texts(sink.calls[-1][1])


def test_alembic_migration_upgrades_existing_database(tmp_path, monkeypatch):
    import sqlite3
    from alembic import command
    from alembic.config import Config
    from app.main import _alembic_upgrade  # noqa: F401  (همان تنظیمات alembic.ini)
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    db = tmp_path / "m.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{db}")
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "app" / "database" / "migrations"))
    command.upgrade(cfg, "g8c4e5f62b79")
    c = sqlite3.connect(db)
    c.execute("insert into exercises (name,muscle_group,is_archived,created_at,media_type,media_size,gif_size,video_size,image_size)"
              " values ('اسکات','پا',0,'2026-01-01','NONE',0,0,0,0)")
    c.commit()
    c.close()
    command.upgrade(cfg, "head")
    c = sqlite3.connect(db)
    assert c.execute("select name, source, customized from exercises").fetchall() == [("اسکات", None, "")]
    assert c.execute("select version_num from alembic_version").fetchone()[0] == "x8a9b0c1d2e3"
