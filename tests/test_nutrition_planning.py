"""برنامه‌ی غذایی: ذخیره/جمع‌ها، API ترکیبی با اعتبار، صفحه‌ی عمومی و کلاینت Freebuff."""
import pytest
from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy import select

from app.bot.setup import create_bot
from app.database.models import Coach, Exercise, Plan, Role, User
from app.public_web import create_app
from app.services import credit_service, nutrition_service, plan_links, program_service as ps, subscription_service as subs
from app.services.storage import LocalStorage
from tests.conftest import COACH_TG_ID, FakeTelegramSession, make_settings
from tests.test_webapp_api import auth, seed_coach

SETTINGS = make_settings()


@pytest.fixture
async def client(session_factory, tmp_path):
    bot = create_bot(SETTINGS, session=FakeTelegramSession())
    app = create_app(session_factory, LocalStorage(tmp_path), bot, SETTINGS)
    async with TestClient(TestServer(app)) as c:
        yield c


NUTRITION = {
    "title": "برنامه حجم", "goal": "muscle_gain", "daily_calories": "2400", "protein_g": "160",
    "carbs_g": "260", "fat_g": "70", "fiber_g": "30", "water_ml": "2500",
    "guidelines": "هر ۳ ساعت یک وعده", "allergies": "لبنیات", "supplements": "کراتین بعد از تمرین",
    "meals": [{
        "title": "صبحانه", "meal_time": "08:00", "notes": "پروتئین بالا", "target_calories": "600",
        "items": [{
            "food_name": "تخم مرغ", "amount": "۳ عدد", "calories": "210", "protein_g": "18",
            "carbs_g": "2", "fat_g": "14", "substitute": "میگو", "notes": "آب‌پز",
        }],
    }],
}


async def test_nutrition_service_saves_totals_and_copies(session_factory):
    async with session_factory() as s:
        u = User(telegram_id=COACH_TG_ID, role=Role.COACH, full_name="Coach")
        s.add(u)
        await s.flush()
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        prog = await ps.create_draft(s, c.id, None, "P")
        await nutrition_service.save(s, prog, NUTRITION)
        await s.commit()
        n = await nutrition_service.current(s, prog.id)
        data = nutrition_service.as_dict(n)
        assert data["goal_label"] == "افزایش حجم عضلانی"
        assert data["totals"] == {"calories": 210.0, "protein_g": 18.0, "carbs_g": 2.0, "fat_g": 14.0}
        assert data["meals"][0]["time"] == "08:00" and data["meals"][0]["totals"]["calories"] == 210.0
        assert data["meals"][0]["items"][0]["substitute"] == "میگو"
        # کپی برنامه، بخش تغذیه را هم می‌آورد (بدون اعتبار)
        n.reload = None
        cloned = await ps.copy_plan(s, c.id, prog)
        copied = nutrition_service.as_dict(await nutrition_service.current(s, cloned.id))
        assert copied["title"] == "برنامه حجم" and copied["totals"]["calories"] == 210.0
        # ویرایش با داده‌ی نامعتبر رد می‌شود
        with pytest.raises(nutrition_service.NutritionError):
            await nutrition_service.save(s, prog, {**NUTRITION, "goal": "unknown"})
        with pytest.raises(nutrition_service.NutritionError):
            await nutrition_service.save(s, prog, {**NUTRITION, "daily_calories": "-5"})
        # پاک‌کردن بخش تغذیه
        await nutrition_service.save(s, prog, None)
        assert await nutrition_service.current(s, prog.id) is None


async def test_combined_plan_credits_public_tabs_and_nutrition_only_plan(client, session_factory):
    coach_id, ex_id = await seed_coach(session_factory)
    plan_links.base_url = "https://fit.example.com"
    try:
        body = {"title": "ترکیبی", "athlete": {"name": "علی", "weight": "80", "height": "180"},
                "sessions": [{"title": "جلسه اول", "items": [{"id": ex_id, "sets": "3", "reps": "10"}]}],
                "nutrition": NUTRITION}
        r = await client.post("/api/plans", headers=auth(COACH_TG_ID, first_name="Coach"), json=body)
        assert r.status == 200, await r.text()
        p = await r.json()
        pid = p["id"]
        assert p["items"] == 1 and p["nutrition"]["title"] == "برنامه حجم"
        assert p["nutrition"]["totals"]["calories"] == 210.0
        # ساخت برنامه‌ی ترکیبی فقط ۱ اعتبار مصرف کرد
        wallet = await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json()
        assert wallet["credits"]["remaining"] == 2

        # فهرست برنامه‌ها نشانگر تغذیه دارد
        plans = await (await client.get("/api/plans", headers=auth(COACH_TG_ID))).json()
        assert plans[0]["has_nutrition"] is True

        # ویرایش فقط بخش تغذیه: ۱ اعتبار، با edit_id یکسان تکرار نمی‌شود
        changed = {**NUTRITION, "meals": [{**NUTRITION["meals"][0], "items": [
            *NUTRITION["meals"][0]["items"],
            {"food_name": "نان سبوس‌دار", "amount": "۲ برش", "calories": "160", "protein_g": "8",
             "carbs_g": "30", "fat_g": "2"},
        ]}]}
        r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG_ID, first_name="Coach"),
                             json={"edit_id": "nut-edit-1", "nutrition": changed})
        assert r.status == 200, await r.text()
        p2 = await r.json()
        assert p2["nutrition"]["totals"]["calories"] == 370.0 and p2["items"] == 1
        wallet = await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json()
        assert wallet["credits"]["remaining"] == 1
        r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG_ID, first_name="Coach"),
                             json={"edit_id": "nut-edit-1", "nutrition": changed})
        assert r.status == 200
        wallet = await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json()
        assert wallet["credits"]["remaining"] == 1
        # ارسال دوباره‌ی همان داده‌ی تغذیه بدون تغییر: رایگان
        r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG_ID, first_name="Coach"),
                             json={"nutrition": changed})
        assert r.status == 200
        wallet = await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json()
        assert wallet["credits"]["remaining"] == 1
        # داده‌ی نامعتبر: خطای 400 و بدون کسر اعتبار
        r = await client.put(f"/api/plans/{pid}", headers=auth(COACH_TG_ID, first_name="Coach"),
                             json={"edit_id": "bad", "nutrition": {"goal": "nope"}})
        assert r.status == 400
        wallet = await (await client.get("/api/wallet", headers=auth(COACH_TG_ID))).json()
        assert wallet["credits"]["remaining"] == 1

        # صفحه‌ی عمومی: هر دو تب همیشه هستند و محتوای تغذیه دیده می‌شود
        r = await client.post(f"/api/plans/{pid}/link", headers=auth(COACH_TG_ID, first_name="Coach"))
        assert r.status == 200
        url = (await r.json())["url"]
        path = url.split("fit.example.com", 1)[1]
        page = await (await client.get(path)).text()
        assert 'id="tab-workout"' in page and 'id="tab-nutrition"' in page
        assert "برنامه تمرینی" in page and "برنامه غذایی" in page
        assert "برنامه حجم" in page and "تخم مرغ" in page and "نان سبوس‌دار" in page
        assert "کاهش چربی" not in page

        # برنامه‌ی فقط تغذیه‌ای (بدون تمرین) مجاز است
        r = await client.post("/api/plans", headers=auth(COACH_TG_ID, first_name="Coach"),
                              json={"title": "فقط تغذیه", "nutrition": NUTRITION, "sessions": []})
        assert r.status == 200, await r.text()
        only = await r.json()
        assert only["items"] == 0 and only["nutrition"]["title"] == "برنامه حجم"

        # حذف برنامه‌ی ترکیبی، بخش تغذیه را هم پاک می‌کند و لینک را می‌بندد
        r = await client.delete(f"/api/plans/{pid}", headers=auth(COACH_TG_ID, first_name="Coach"))
        assert r.status == 200
        assert (await client.get(path)).status == 404
        async with session_factory() as s:
            from app.database.models import NutritionPlan
            assert (await s.execute(select(NutritionPlan).where(NutritionPlan.program_id == pid))).first() is None
    finally:
        plan_links.base_url = ""


async def test_public_page_without_nutrition_shows_placeholder(client, session_factory):
    coach_id, ex_id = await seed_coach(session_factory)
    plan_links.base_url = "https://fit.example.com"
    try:
        r = await client.post("/api/plans", headers=auth(COACH_TG_ID, first_name="Coach"),
                              json={"title": "فقط تمرین",
                                    "sessions": [{"title": "S1", "items": [{"id": ex_id, "sets": "3"}]}]})
        assert r.status == 200
        pid = (await r.json())["id"]
        url = (await (await client.post(f"/api/plans/{pid}/link",
                                        headers=auth(COACH_TG_ID, first_name="Coach"))).json())["url"]
        html = await (await client.get(url.split("fit.example.com", 1)[1])).text()
        assert "برنامه تمرینی" in html and "برنامه غذایی" in html
        assert "missing" in html and "ثبت نشده" in html
    finally:
        plan_links.base_url = ""


def test_freebuff_builder_rejects_unknown_fields_and_uses_explicit_model():
    from app.services import freebuff
    kwargs = freebuff.build_kwargs(freebuff.DEFAULT_MODEL, temperature=0.2, max_tokens=50, top_p=None)
    assert kwargs == {"model": "deepseek-v4.1-flash", "temperature": 0.2, "max_tokens": 50}
    with pytest.raises(ValueError):
        freebuff.build_kwargs("deepseek-v4.1-flash", unknown_field=1)
    with pytest.raises(ValueError):
        freebuff.build_kwargs("deepseek-v4.1-flash", response_format={"type": "json_object"})
