"""برنامه‌ی غذایی در ربات: نمایش برای مربی + ویرایش سریع خلاصه و اهداف (وعده‌ها در Mini App).

ویرایش خلاصه هیچ اعتبار جداگانه‌ای مصرف نمی‌کند؛ قواعد اعتبار برنامه دست‌نخورده است.
"""
from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message, WebAppInfo
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.states import CoachStates
from app.config import Settings
from app.database.models import Program, Role
from app.handlers.helpers import arg, btn, current_coach, kb, reusable, show
from app.handlers.render import nutrition_text
from app.security.authorization import AuthContext
from app.services import nutrition_service, plan_links, program_service as ps
from app.services.notification_service import safe_send
from app.utils.text import esc

router = Router(name="coach_nutrition")
router.callback_query.filter(RoleFilter(Role.COACH))
router.message.filter(RoleFilter(Role.COACH))

TEMPLATE = (
    "خلاصه‌ی برنامه‌ی غذایی را در خط‌های «کلید: مقدار» بفرستید. هر خطی که ندهید تغییر نمی‌کند.\n"
    "مثال:\n"
    "<code>عنوان: برنامه‌ی حجم</code>\n"
    "<code>هدف: افزایش حجم عضلانی</code>\n"
    "<code>کالری: 2400</code>\n"
    "<code>پروتئین: 160</code>\n"
    "<code>کربوهیدرات: 260</code>\n"
    "<code>چربی: 70</code>\n"
    "<code>فیبر: 30</code>\n"
    "<code>آب: 2500</code>\n"
    "<code>نکات: هر ۳ ساعت یک وعده</code>\n"
    "<code>حساسیت‌ها: لبنیات</code>\n"
    "<code>مکمل‌ها: کراتین بعد از تمرین</code>\n\n"
    "وعده‌ها و اقلام غذایی را در Mini App ویرایش کنید."
)
GOAL_WORDS = {**{label: key for key, label in nutrition_service.GOALS.items()},
              **{key: key for key in nutrition_service.GOALS},
              "کاهش وزن": "fat_loss", "چربی‌سوزی": "fat_loss", "حجم": "muscle_gain", "تثبیت": "maintenance"}


def _menu(p: Program, n, settings: Settings):
    rows = []
    base = (settings.public_base_url or "").rstrip("/")
    if base:
        rows.append([InlineKeyboardButton(text="✏️ ویرایش کامل در Mini App",
                                         web_app=WebAppInfo(url=f"{base}/app?startapp=plans"))])
    rows.append([btn("✏️ ویرایش خلاصه و اهداف در ربات", f"nut:ed:{p.id}")])
    rows.append([btn("⬅️ بازگشت به برنامه", f"prg:v:{p.id}:0"),
                 btn("🏠 منوی اصلی", "nv:home")])
    return kb(rows)


@router.callback_query(F.data.startswith("nut:menu:"))
async def nutrition_menu(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, settings: Settings):
    coach = await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, arg(cb, 2), fresh=True)
    if p is None:
        await cb.answer("برنامه پیدا نشد.", show_alert=True)
        return
    plan_links.touch(p)
    n = await nutrition_service.current(session, p.id)
    await show(cb, nutrition_text(n, title=p.title), _menu(p, n, settings))


@router.callback_query(F.data.startswith("nut:ed:"))
async def nutrition_edit_start(cb: CallbackQuery, session: AsyncSession, auth: AuthContext,
                               state: FSMContext, settings: Settings):
    coach = await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, arg(cb, 2), fresh=True)
    if p is None:
        await cb.answer("برنامه پیدا نشد.", show_alert=True)
        return
    await state.set_state(CoachStates.nutrition_summary)
    await state.update_data(nut_pid=p.id)
    back = kb([[btn("⬅️ انصراف", f"nut:menu:{p.id}")]])
    if isinstance(cb, CallbackQuery):
        await cb.message.answer(TEMPLATE, reply_markup=back)
        await cb.answer()
    else:
        await cb.answer(TEMPLATE, reply_markup=back)


@router.message(StateFilter(CoachStates.nutrition_summary), F.text)
async def nutrition_edit_save(message: Message, session: AsyncSession, auth: AuthContext,
                              state: FSMContext, settings: Settings):
    coach = await current_coach(session, auth)
    data = await state.get_data()
    p = await ps.get_for_coach(session, coach.id, int(data.get("nut_pid") or 0), fresh=True)
    if p is None:
        await state.clear()
        await message.answer("برنامه پیدا نشد.")
        return
    n = await nutrition_service.current(session, p.id)
    payload = nutrition_service.editable(n) or {"meals": []}
    if not payload.get("title") and ps.is_named(p):
        payload["title"] = p.title
    mapping = {
        "عنوان": "title", "title": "title", "هدف": "goal", "goal": "goal",
        "کالری": "daily_calories", "کالری روزانه": "daily_calories", "daily_calories": "daily_calories",
        "پروتئین": "protein_g", "protein_g": "protein_g",
        "کربوهیدرات": "carbs_g", "carbs_g": "carbs_g",
        "چربی": "fat_g", "fat_g": "fat_g", "فیبر": "fiber_g", "fiber_g": "fiber_g",
        "آب": "water_ml", "water_ml": "water_ml",
        "نکات": "guidelines", "توصیه": "guidelines", "guidelines": "guidelines",
        "حساسیت": "allergies", "حساسیت‌ها": "allergies", "allergies": "allergies",
        "مکمل": "supplements", "مکمل‌ها": "supplements", "supplements": "supplements",
    }
    changed = 0
    for raw in message.text.splitlines():
        key, sep, value = raw.partition(":")
        if not sep:
            continue
        key, value = key.strip().lower(), value.strip()
        field = mapping.get(key) or mapping.get(raw.partition(":")[0].strip())
        if not field:
            continue
        if field == "goal":
            value = GOAL_WORDS.get(value, value)
        payload[field] = value
        changed += 1
    if not changed:
        await message.answer("هیچ خط معتبری پیدا نشد.\n\n" + TEMPLATE)
        return
    try:
        await nutrition_service.save(session, p, payload)
    except nutrition_service.NutritionError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}\n\n" + TEMPLATE)
        return
    await session.commit()
    await state.clear()
    n = await nutrition_service.current(session, p.id)
    await message.answer("✅ خلاصه‌ی برنامه‌ی غذایی ذخیره شد.")
    await message.answer(nutrition_text(n, title=p.title), reply_markup=_menu(p, n, settings))


def build_router() -> Router:
    return reusable(router)
