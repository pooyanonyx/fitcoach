"""کتابخانه‌ی حرکات برای مربی: فقط مرور و مشاهده‌ی آموزش (هیچ افزودن/ویرایش/حذفی وجود ندارد).

مدیریت کتابخانه و رسانه‌ها فقط در app/handlers/admin/exercises.py و فقط برای ادمین است.
"""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.states import CoachStates
from app.database.models import Role
from app.handlers.helpers import PER_PAGE, arg, btn, kb, pager, reusable, show
from app.services import exercise_service as es
from app.services.notification_service import send_exercise_media
from app.services.storage import LocalStorage
from app.utils.text import esc

router = Router(name="library")
router.message.filter(RoleFilter(Role.COACH))
router.callback_query.filter(RoleFilter(Role.COACH))
G = es.MUSCLE_GROUPS
ALL, SEARCH = 90, 91
EQ = es.EQUIPMENT_KEYS


async def _eq(state: FSMContext) -> str | None:
    """فیلتر تجهیزات فعال (در FSM می‌ماند تا با گروه/جستجو ترکیب شود)."""
    return (await state.get_data()).get("lib_eq")


def eq_line(eq: str | None) -> str:
    return f"\n🧰 فیلتر تجهیزات: <b>{es.EQUIPMENT_FA[eq]}</b>" if eq in es.EQUIPMENT_FA else ""


async def _home(target, eq: str | None = None):
    rows = [[btn("🔍 جستجو", "lib:s"), btn("📚 همه‌ی حرکات", f"lib:g:{ALL}:0")]]
    for i in range(0, len(G), 2):
        rows.append([btn(G[j], f"lib:g:{j}:0") for j in (i, i + 1) if j < len(G)])
    rows.append([btn("🧰 فیلتر تجهیزات" if not eq else "🧰 تغییر تجهیزات", "lib:e")]
                + ([btn("✖️ حذف فیلتر", "lib:ec")] if eq else []))
    await show(target, "<b>کتابخانه‌ی حرکات</b>\nگروه عضلانی را انتخاب کنید، جستجو کنید یا با تجهیزات فیلتر کنید."
                       f"{eq_line(eq)}\n🎞 GIF   🖼 تصویر   🎬 MP4   👁 لینک ویدئو\n"
                       "<i>حرکات را هنگام ساخت برنامه انتخاب می‌کنید؛ این بخش برای مشاهده‌ی آموزش است.</i>", kb(rows))


@router.message(F.text == M.C_LIBRARY)
async def library_menu(message: Message, state: FSMContext):
    await state.clear()
    await _home(message)


@router.callback_query(F.data == "lib:home")
async def home_cb(cb: CallbackQuery, state: FSMContext):
    await _home(cb, await _eq(state))


@router.callback_query(F.data == "lib:e")
async def eq_pick(cb: CallbackQuery):
    rows = [[btn(es.EQUIPMENT_FA[EQ[j]], f"lib:es:{j}") for j in (i, i + 1) if j < len(EQ)] for i in range(0, len(EQ), 2)]
    rows.append([btn("⬅️ بازگشت", "lib:home")])
    await show(cb, "🧰 تجهیزاتِ موردنظر را انتخاب کنید:", kb(rows))


@router.callback_query(F.data.startswith("lib:es:"))
async def eq_set(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    i = arg(cb, 2, -1)
    if not 0 <= i < len(EQ):
        await cb.answer("نامعتبر.", show_alert=True)
        return
    await state.update_data(lib_eq=EQ[i])
    await _list(cb, session, ALL, 0, eq=EQ[i])


@router.callback_query(F.data == "lib:ec")
async def eq_clear(cb: CallbackQuery, state: FSMContext):
    await state.update_data(lib_eq=None)
    await _home(cb)


async def _list(target, session, g: int, page: int, q: str | None = None, eq: str | None = None):
    eq = eq if eq in es.EQUIPMENT_FA else None
    if g == SEARCH and q:
        rows, total = await es.search(session, query=q, equipment=eq, offset=page * PER_PAGE, limit=PER_PAGE)
        title, pg = f"نتایج «{esc(q)}»", f"lib:r"
    elif 0 <= g < len(G):
        rows, total = await es.search(session, group=G[g], equipment=eq, offset=page * PER_PAGE, limit=PER_PAGE)
        title, pg = esc(G[g]), f"lib:g:{g}"
    else:
        g = ALL
        rows, total = await es.search(session, equipment=eq, offset=page * PER_PAGE, limit=PER_PAGE)
        title, pg = "همه‌ی حرکات", f"lib:g:{ALL}"
    title += eq_line(eq).replace("\n", " · ")
    buttons = [[btn(f"{e.name}  {es.media_badges(e)}".rstrip(), f"lib:x:{e.id}:{g}:{page}")] for e in rows]
    buttons.append(pager(pg, page, total))
    buttons.append([btn("⬅️ گروه‌ها", "lib:home"), btn("🧰 تجهیزات", "lib:e")])
    await show(target, f"<b>{title}</b> ({total})" if total else f"<b>{title}</b>\nحرکتی پیدا نشد.",
               kb([b for b in buttons if b]))


@router.callback_query(F.data.startswith("lib:g:"))
async def group_list(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    await _list(cb, session, arg(cb, 2), arg(cb, 3), eq=await _eq(state))


@router.callback_query(F.data == "lib:s")
async def search_ask(cb: CallbackQuery, state: FSMContext):
    await state.set_state(CoachStates.lib_search)
    await show(cb, "🔍 بخشی از نام حرکت را بفرستید:", kb([[btn("⬅️ بازگشت", "lib:home")]]))


@router.message(CoachStates.lib_search, F.text)
async def search_run(message: Message, session: AsyncSession, state: FSMContext):
    q = " ".join(message.text.split())[:60]
    eq = await _eq(state)
    _, total = await es.search(session, query=q, equipment=eq, limit=1)
    if not total:
        await message.answer(f"چیزی برای «{esc(q)}» پیدا نشد؛ عبارت دیگری بفرستید.",
                             reply_markup=kb([[btn("⬅️ بازگشت", "lib:home")]]))
        return
    await state.set_state(None)
    await state.update_data(lib_q=q)
    await _list(message, session, SEARCH, 0, q, eq)


@router.callback_query(F.data.startswith("lib:r:"))
async def search_page(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    data = await state.get_data()
    await _list(cb, session, SEARCH, arg(cb, 2), data.get("lib_q"), data.get("lib_eq"))


@router.callback_query(F.data.startswith("lib:x:"))
async def detail(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    """نمایش حرکت با همه‌ی رسانه‌های موجود (GIF، تصویر، MP4، لینک). فقط مشاهده؛ هیچ دکمه‌ی ویرایشی نیست."""
    ex = await es.get_central(session, arg(cb, 2))
    if ex is None:
        await cb.answer("حرکت پیدا نشد.", show_alert=True)
        return
    g, page = arg(cb, 3, ALL), arg(cb, 4)
    back = f"lib:r:{page}" if g == SEARCH else f"lib:g:{g}:{page}"
    rows = []
    if ex.has_media:
        rows.append([btn("▶️ نمایش همه", f"lib:m:{ex.id}")])
        per_kind = [btn(f"{es.KIND_ICON[k]} {es.KIND_LABEL[k]}", f"lib:mk:{k}:{ex.id}")
                    for k in ("gif", "image", "mp4") if es.has_kind(ex, k)]
        if per_kind:
            rows.append(per_kind)
        if ex.video_url:
            rows.append([InlineKeyboardButton(text="👁 مشاهده ویدئو", url=ex.video_url)])
    rows.append([btn("🔗 اشتراک‌گذاری", f"shr:{ex.id}")])
    rows.append([btn("⬅️ بازگشت", back)])
    have = [f"{es.KIND_ICON[k]} {es.KIND_LABEL[k]}" for k in es.KINDS if es.has_kind(ex, k)]
    info = [f"<b>{esc(ex.name)}</b>", f"گروه: {esc(ex.muscle_group)}"]
    if ex.equipment:
        info.append(f"🧰 تجهیزات: {esc(es.equipment_text(ex))}")
    info.append(f"آموزش: {'، '.join(have) if have else 'هنوز آموزشی ثبت نشده'}")
    if es.is_persian(ex.instructions):     # متن انگلیسیِ upstream نمایش داده نمی‌شود
        steps = [f"{i}. {esc(ln)}" for i, ln in enumerate(ex.instructions.splitlines(), 1)]
        info.append("\n<b>مراحل اجرا</b>\n" + "\n".join(steps))
    await show(cb, "\n".join(info)[:4000], kb(rows))


@router.callback_query(F.data.startswith("lib:m:"))
async def play(cb: CallbackQuery, session: AsyncSession, bot: Bot, files: LocalStorage):
    ex = await es.get_central(session, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await send_exercise_media(bot, files, cb.message.chat.id, ex)
    await cb.answer()


@router.callback_query(F.data.startswith("lib:mk:"))
async def play_kind(cb: CallbackQuery, session: AsyncSession, bot: Bot, files: LocalStorage):
    kind = cb.data.split(":")[2]
    ex = await es.get_central(session, arg(cb, 3))
    if ex is None or kind not in es.KINDS:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await send_exercise_media(bot, files, cb.message.chat.id, ex, only=kind)
    await cb.answer()


def build_router() -> Router:
    return reusable(router)
