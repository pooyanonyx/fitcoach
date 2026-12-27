"""برنامه‌ی غذایی حرفه‌ای برای هر برنامه‌ی مراجع (یک‌به‌یک با Program).

ساختار: هدف و اهداف روزانه‌ی درشت‌مغذی ← وعده‌ها (با ساعت، راهنما و هدف اختیاری) ←
اقلام غذایی هر وعده (مقدار، کالری و درشت‌مغذی، جایگزین و توضیح). جمع کالری/درشت‌مغذی‌ها
از روی اقلام محاسبه می‌شود. اعتبار جداگانه‌ای ندارد: ساخت/ویرایش بخش تغذیه در همان
تراکنش اعتباری برنامه انجام می‌شود (یک برنامه = یک اعتبار ساخت یا ویرایش).
"""
from __future__ import annotations

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import NutritionItem, NutritionMeal, NutritionPlan, Program

MAX_MEALS = 20
MAX_ITEMS = 60
MAX_CALORIES = 20000
MAX_MACRO = 2000.0
MAX_FIBER = 300.0
MAX_WATER_ML = 15000
MAX_TARGET_CALORIES = 10000

GOALS = {
    "fat_loss": "کاهش چربی",
    "muscle_gain": "افزایش حجم عضلانی",
    "maintenance": "تثبیت وزن",
    "performance": "عملکرد ورزشی",
    "health": "سلامت و تناسب",
}
_NUM_TRANS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩٫", "01234567890123456789.")


class NutritionError(Exception):
    """خطای قابل‌نمایش درباره‌ی برنامه‌ی غذایی."""


def _clean(value, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _text(value, limit: int) -> str | None:
    text = str(value or "").strip()[:limit]
    return text or None


def _number(value, *, limit: float, field: str, integer: bool = False) -> float | int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise NutritionError(f"مقدار {field} نامعتبر است.")
    raw = str(value).strip().translate(_NUM_TRANS).replace(",", "")
    try:
        num = float(raw)
    except (TypeError, ValueError):
        raise NutritionError(f"مقدار {field} نامعتبر است.") from None
    if num != num or num in (float("inf"), float("-inf")):
        raise NutritionError(f"مقدار {field} نامعتبر است.")
    if num < 0:
        raise NutritionError(f"مقدار {field} نمی‌تواند منفی باشد.")
    if num > limit:
        raise NutritionError(f"مقدار {field} بیش از حد مجاز است.")
    if integer:
        return int(round(num))
    return round(num, 1)


def _int(value, *, limit: float, field: str) -> int | None:
    return _number(value, limit=limit, field=field, integer=True)


def _item_payload(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise NutritionError("ساختار قلم غذایی نامعتبر است.")
    return {
        "food_name": _clean(raw.get("food_name") or raw.get("name"), 160),
        "amount": _text(raw.get("amount"), 60),
        "calories": _number(raw.get("calories"), limit=MAX_CALORIES, field="کالری"),
        "protein_g": _number(raw.get("protein_g"), limit=MAX_MACRO, field="پروتئین"),
        "carbs_g": _number(raw.get("carbs_g"), limit=MAX_MACRO, field="کربوهیدرات"),
        "fat_g": _number(raw.get("fat_g"), limit=MAX_MACRO, field="چربی"),
        "substitute": _text(raw.get("substitute"), 160),
        "notes": _text(raw.get("notes"), 300),
    }


def _meal_payload(raw: dict) -> dict:
    if not isinstance(raw, dict):
        raise NutritionError("ساختار وعده نامعتبر است.")
    items_raw = raw.get("items") or []
    if not isinstance(items_raw, list) or len(items_raw) > MAX_ITEMS:
        raise NutritionError(f"تعداد اقلام هر وعده حداکثر {MAX_ITEMS} است.")
    items = [it for it in (_item_payload(x) for x in items_raw) if it["food_name"]]
    return {
        "title": _clean(raw.get("title"), 80) or "وعده",
        "meal_time": _text(raw.get("meal_time", raw.get("time")), 20),
        "notes": _text(raw.get("notes"), 500),
        "target_calories": _int(raw.get("target_calories"),
                                limit=MAX_TARGET_CALORIES, field="کالری هدف وعده"),
        "target_protein_g": _number(raw.get("target_protein_g"), limit=MAX_MACRO, field="پروتئین هدف وعده"),
        "target_carbs_g": _number(raw.get("target_carbs_g"), limit=MAX_MACRO, field="کربوهیدرات هدف وعده"),
        "target_fat_g": _number(raw.get("target_fat_g"), limit=MAX_MACRO, field="چربی هدف وعده"),
        "items": items,
    }


def _parse(payload: dict) -> dict:
    if not isinstance(payload, dict):
        raise NutritionError("ساختار برنامه‌ی غذایی نامعتبر است.")
    goal = _text(payload.get("goal"), 24)
    if goal and goal not in GOALS:
        raise NutritionError("هدف برنامه‌ی غذایی نامعتبر است.")
    meals_raw = payload.get("meals") or []
    if not isinstance(meals_raw, list) or len(meals_raw) > MAX_MEALS:
        raise NutritionError(f"تعداد وعده‌ها حداکثر {MAX_MEALS} است.")
    meals = [_meal_payload(m) for m in meals_raw if isinstance(m, dict) and m]
    return {
        "title": _clean(payload.get("title"), 120),
        "goal": goal,
        "daily_calories": _int(payload.get("daily_calories"), limit=MAX_CALORIES, field="کالری روزانه"),
        "protein_g": _number(payload.get("protein_g"), limit=MAX_MACRO, field="پروتئین روزانه"),
        "carbs_g": _number(payload.get("carbs_g"), limit=MAX_MACRO, field="کربوهیدرات روزانه"),
        "fat_g": _number(payload.get("fat_g"), limit=MAX_MACRO, field="چربی روزانه"),
        "fiber_g": _number(payload.get("fiber_g"), limit=MAX_FIBER, field="فیبر روزانه"),
        "water_ml": _int(payload.get("water_ml"), limit=MAX_WATER_ML, field="آب روزانه"),
        "guidelines": _text(payload.get("guidelines"), 3000),
        "allergies": _text(payload.get("allergies"), 1000),
        "supplements": _text(payload.get("supplements"), 1500),
        "meals": meals,
    }


def is_empty(data: dict) -> bool:
    """هیچ داده‌ی معناداری ندارد (برای پاک‌کردن بخش تغذیه)."""
    scalars = ("title", "goal", "daily_calories", "protein_g", "carbs_g", "fat_g", "fiber_g",
               "water_ml", "guidelines", "allergies", "supplements")
    if any(data.get(k) not in (None, "") for k in scalars):
        return False
    return not any(m["items"] or m["notes"] or m["title"] != "وعده" or m["meal_time"]
                   or any(m.get(k) is not None for k in
                          ("target_calories", "target_protein_g", "target_carbs_g", "target_fat_g"))
                   for m in data["meals"])


async def current(session: AsyncSession, program_id: int) -> NutritionPlan | None:
    return (await session.execute(
        select(NutritionPlan).where(NutritionPlan.program_id == program_id).execution_options(populate_existing=True)
    )).scalar_one_or_none()


def has_content(n: NutritionPlan | None) -> bool:
    if n is None:
        return False
    if any((n.title, n.goal, n.daily_calories is not None, n.protein_g is not None, n.carbs_g is not None,
            n.fat_g is not None, n.fiber_g is not None, n.water_ml is not None, n.guidelines, n.allergies,
            n.supplements)):
        return True
    return any(m.items or m.notes or m.meal_time or m.target_calories is not None
               or m.target_protein_g is not None or m.target_carbs_g is not None
               or m.target_fat_g is not None or (m.title and m.title != "وعده") for m in n.meals)


def has_content_dict(data: dict | None) -> bool:
    """همان has_content برای خروجی as_dict (مثلاً در خروجی‌های آفلاین)."""
    if not data:
        return False
    if any(data.get(k) not in (None, "") for k in
           ("title", "goal", "daily_calories", "protein_g", "carbs_g", "fat_g", "fiber_g",
            "water_ml", "guidelines", "allergies", "supplements")):
        return True
    return bool(data.get("meals"))


def editable(n: NutritionPlan | None) -> dict | None:
    """همان چیزی که مربی وارد کرده (بدون شناسه و جمع‌ها)؛ برای تشخیص تغییر واقعی در ویرایش."""
    if n is None:
        return None
    return {
        "title": n.title or "", "goal": n.goal or "",
        "daily_calories": n.daily_calories, "protein_g": n.protein_g, "carbs_g": n.carbs_g,
        "fat_g": n.fat_g, "fiber_g": n.fiber_g, "water_ml": n.water_ml,
        "guidelines": n.guidelines or "", "allergies": n.allergies or "", "supplements": n.supplements or "",
        "meals": [{
            "title": m.title or "", "meal_time": m.meal_time or "", "notes": m.notes or "",
            "target_calories": m.target_calories, "target_protein_g": m.target_protein_g,
            "target_carbs_g": m.target_carbs_g, "target_fat_g": m.target_fat_g,
            "items": [{
                "food_name": i.food_name, "amount": i.amount or "", "calories": i.calories,
                "protein_g": i.protein_g, "carbs_g": i.carbs_g, "fat_g": i.fat_g,
                "substitute": i.substitute or "", "notes": i.notes or "",
            } for i in m.items],
        } for m in n.meals],
    }


def _sum(items, attr: str) -> float:
    return round(sum(float(getattr(i, attr) or 0) for i in items), 1)


def as_dict(n: NutritionPlan | None) -> dict | None:
    """خروجی API/Mini App و صفحه‌ی عمومی؛ جمع‌های هر وعده و کل روز محاسبه می‌شود."""
    if n is None:
        return None
    all_items: list[NutritionItem] = []
    meals = []
    for m in n.meals:
        all_items.extend(m.items)
        totals = {k: _sum(m.items, k) for k in ("calories", "protein_g", "carbs_g", "fat_g")}
        meals.append({
            "id": m.id, "position": m.position, "title": m.title, "time": m.meal_time or "",
            "notes": m.notes or "", "target_calories": m.target_calories,
            "target_protein_g": m.target_protein_g, "target_carbs_g": m.target_carbs_g,
            "target_fat_g": m.target_fat_g, "totals": totals,
            "items": [{
                "id": i.id, "position": i.position, "food_name": i.food_name, "amount": i.amount or "",
                "calories": i.calories, "protein_g": i.protein_g, "carbs_g": i.carbs_g, "fat_g": i.fat_g,
                "substitute": i.substitute or "", "notes": i.notes or "",
            } for i in m.items],
        })
    return {
        "title": n.title or "", "goal": n.goal or "",
        "goal_label": GOALS.get(n.goal or "", ""),
        "daily_calories": n.daily_calories, "protein_g": n.protein_g, "carbs_g": n.carbs_g,
        "fat_g": n.fat_g, "fiber_g": n.fiber_g, "water_ml": n.water_ml,
        "guidelines": n.guidelines or "", "allergies": n.allergies or "", "supplements": n.supplements or "",
        "meals": meals,
        "totals": {k: _sum(all_items, k) for k in ("calories", "protein_g", "carbs_g", "fat_g")},
    }


async def save(session: AsyncSession, program: Program, payload: dict | None) -> NutritionPlan | None:
    """ذخیره‌ی کامل بخش تغذیه‌ی یک برنامه. payload=None یعنی حذف برنامه‌ی غذایی."""
    existing = await current(session, program.id)
    if payload is None:
        if existing is not None:
            await session.delete(existing)
            await session.flush()
        return None
    data = _parse(payload)
    if existing is None and is_empty(data):
        return None
    plan = existing
    if plan is None:
        plan = NutritionPlan(program_id=program.id)
        session.add(plan)
    for key in ("title", "goal", "daily_calories", "protein_g", "carbs_g", "fat_g", "fiber_g",
                "water_ml", "guidelines", "allergies", "supplements"):
        setattr(plan, key, data[key])
    plan.meals = [
        NutritionMeal(
            position=pos, title=m["title"], meal_time=m["meal_time"], notes=m["notes"],
            target_calories=m["target_calories"], target_protein_g=m["target_protein_g"],
            target_carbs_g=m["target_carbs_g"], target_fat_g=m["target_fat_g"],
            items=[NutritionItem(position=ipos, **it) for ipos, it in enumerate(m["items"], 1)],
        )
        for pos, m in enumerate(data["meals"], 1)
    ]
    await session.flush()
    await session.refresh(plan, ["meals"])
    return plan


async def copy(session: AsyncSession, source: Program, target: Program) -> NutritionPlan | None:
    """کپی برنامه‌ی غذایی هنگام کپی/تکثیر برنامه (بدون مصرف اعتبار؛ مصرف در تأیید برنامه است)."""
    n = await current(session, source.id)
    if n is None or not has_content(n):
        return None
    return await save(session, target, editable(n))


async def delete_for_program(session: AsyncSession, program_id: int) -> None:
    """حذف کامل بخش تغذیه (برای حذف/پاکسازی برنامه؛ بدون دست‌زدن به جدول‌های دیگر)."""
    plan_ids = select(NutritionPlan.id).where(NutritionPlan.program_id == program_id)
    meal_ids = select(NutritionMeal.id).where(NutritionMeal.nutrition_id.in_(plan_ids))
    await session.execute(delete(NutritionItem).where(NutritionItem.meal_id.in_(meal_ids)))
    await session.execute(delete(NutritionMeal).where(NutritionMeal.nutrition_id.in_(plan_ids)))
    await session.execute(delete(NutritionPlan).where(NutritionPlan.program_id == program_id))
    await session.flush()
