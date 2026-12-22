"""برنامه‌ساز مربی.

جریان: نام برنامه → انتخاب حرکت (چندتایی، با ✅) → مرور و جزئیات اختیاری → «تأیید و ذخیره» → انتخاب قالب خروجی
(PDF / Excel / TXT یا «فعلاً نه»). هیچ خروجی‌ای خودکار ساخته نمی‌شود؛ فقط با انتخاب صریح مربی.
همه‌ی حالت‌ها در دیتابیس ذخیره می‌شوند؛ با ری‌استارت ربات پیش‌نویس از بین نمی‌رود.
برنامه‌ی مستقل (بدون ورزشکار) و برنامه‌ی ورزشکار از همین جریان استفاده می‌کنند؛ فقط انتشار مخصوص ورزشکار است.
"""
from __future__ import annotations

import math
import secrets

from aiogram import Bot, F, Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import menus as M
from app.bot.states import CoachStates
from app.database.models import Athlete, Program, ProgramStatus
from app.handlers import exports
from app.handlers.helpers import PER_PAGE, arg, btn, current_coach, kb, pager, reusable, show
from app.handlers.render import STATUS_LABEL, details_text, items_block, media_marks, program_text
from app.security.authorization import AuthContext, coach_can_access_athlete
from app.services import plan_links
from app.services import credit_service, entitlement_service as ents, exercise_service as es, export_quota_service as eqs, program_service as ps, subscription_service as subs
from app.services.notification_service import safe_send, send_exercise_media
from app.services.storage import LocalStorage
from app.utils.dates import fmt_date
from app.utils.text import esc

router = Router(name="coach_builder")
G = es.MUSCLE_GROUPS
GROUP_ALL, GROUP_SEARCH = 90, 91          # شناسه‌های ویژه‌ی نمای انتخاب حرکت
ITEMS_PER_PAGE = 8
PRESETS = [(3, "12"), (4, "10"), (5, "5"), (3, "15"), (4, "8-12"), (3, "تا ناتوانی")]
RESTS = [30, 60, 90, 120]
RENEW = ("⛔ اشتراک شما منقضی است؛ برای ساخت یا ویرایش برنامه ابتدا از «اشتراک من» تمدید کنید.\n"
         "مشاهده و خروجی گرفتن از برنامه‌های قبلی همچنان آزاد است.")


def _back_row(pid: int):
    return [btn("↩️ بازگشت به حرکات", f"bld:o:{pid}:0")]


# ======================= ابزارهای مشترک =======================
async def _deny(target, text: str) -> None:
    if isinstance(target, CallbackQuery):
        await target.answer(text, show_alert=True)
    else:
        await target.answer(text)


async def _editable(target, session, auth, program_id) -> tuple[object, Program] | None:
    """مالکیت + اشتراک فعال + غیر بایگانی. در صورت خطا پیام می‌دهد و None برمی‌گرداند."""
    coach = await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, program_id, fresh=True)
    if p is None:
        await _deny(target, "برنامه پیدا نشد.")
        return None
    if not (await ents.for_coach(session, coach)).can_create_plan:
        await _deny(target, RENEW)
        return None
    if p.status == ProgramStatus.ARCHIVED:
        await _deny(target, "برنامه‌ی بایگانی‌شده قابل ویرایش نیست.")
        return None
    return coach, p


def _building(p: Program) -> bool:
    """هنوز مرحله‌ی ساخت (قبل از «تأیید و ذخیره»)."""
    return ps.is_building(p)


async def _ask_edit_confirm(target, p: Program) -> None:
    """تأیید صریح پیش از ویرایش برنامه‌ی ذخیره‌شده؛ ۱ اعتبار پس از اولین تغییر موفق مصرف می‌شود."""
    await show(target,
               f"✏️ <b>ویرایش برنامه «{esc(p.title)}»</b>\n\n"
               "برای این ویرایش <b>۱ اعتبار</b> مصرف می‌شود.\n"
               "اگر تغییر ندهید، لغو کنید یا ذخیره ناموفق باشد، اعتباری کم نمی‌شود.\n"
               "پس از تأیید، اولین تغییر موفق یک بار ۱ اعتبار مصرف می‌کند.",
               kb([[btn("✅ بله، ویرایش (۱ اعتبار)", f"bld:edy:{p.id}")],
                   [btn("⬅️ انصراف", f"prg:v:{p.id}:0")]]))


async def _editable_mut(target, session, auth, program_id):
    """مثل _editable، اما برای تغییر برنامه‌ی ذخیره‌شده نشست ویرایش تأییدشده لازم است."""
    r = await _editable(target, session, auth, program_id)
    if not r:
        return None
    _, p = r
    if not _building(p) and not p.edit_token:
        await _ask_edit_confirm(target, p)
        return None
    return r


async def _save_edit(session, p: Program, target=None) -> bool:
    """پس از تغییر موفق: مصرف اتمی و idempotent یک اعتبار برای این نشست ویرایش."""
    if _building(p):
        return True
    try:
        await ps.charge_edit(session, p, p.edit_token or None)
    except ps.ProgramError as exc:
        await session.rollback()
        if isinstance(target, CallbackQuery):
            await target.answer(str(exc), show_alert=True)
        elif target is not None:
            await target.answer(f"⚠️ {esc(str(exc))}")
        return False
    return True


@router.callback_query(F.data.startswith("bld:ed:"))
async def edit_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    if _building(r[1]):
        await _program_screen(cb, session, r[1])
        return
    await _ask_edit_confirm(cb, r[1])


@router.callback_query(F.data.startswith("bld:edy:"))
async def edit_confirm(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    p = r[1]
    if not _building(p):
        p.edit_token = secrets.token_hex(8)
        await session.flush()
    await _program_screen(cb, session, p, 0,
                          notice="✏️ حالت ویرایش فعال شد. اولین تغییر موفق ۱ اعتبار مصرف می‌کند؛ "
                                 "اگر تغییری ذخیره نشود، اعتباری کم نمی‌شود.")


def _sfx(sid: int) -> str:
    """شناسه‌ی جلسه در انتهای callback؛ در برنامه‌ی تک‌جلسه‌ای چیزی اضافه نمی‌شود."""
    return f":{sid}" if sid else ""


def _sid_of(p: Program, item_id: int) -> int:
    for _, day, items in ps.sessions(p, with_empty=True):
        if day is not None and any(it.id == item_id for it in items):
            return day.id
    return 0


def _pick_sid(p: Program, sid: int) -> int | None:
    """۰ برای برنامه‌ی ساده؛ None اگر جلسه‌ی دکمه دیگر وجود ندارد."""
    if not p.days:
        return 0
    if not sid:
        return p.days[0].id
    return sid if any(d.id == sid for d in p.days) else None


def _number(p: Program, sid: int) -> int:
    return next((i for i, d in enumerate(p.days, 1) if d.id == sid), 1)


# ======================= شروع =======================
async def _start(target, session, state: FSMContext, coach, athlete_id: int | None):
    """گام ۱: نام برنامه. بعد از آن انتخاب حرکت‌ها."""
    try:
        p = await ps.start_draft(session, coach.id, athlete_id)
    except ps.ProgramError as exc:
        await _deny(target, str(exc))
        return
    await _ask_title(target, state, p)


@router.message(F.text == M.C_BUILD_STANDALONE)
async def build_standalone(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    """مسیر مستقل: بدون ورزشکار؛ کتابخانه‌ی حرکات بلافاصله باز می‌شود."""
    await state.clear()
    coach = await current_coach(session, auth)
    if not (await ents.for_coach(session, coach)).can_create_plan:
        await message.answer(RENEW)
        return
    await _start(message, session, state, coach, None)


@router.message(F.text == M.C_BUILD_ATHLETE)
async def build_for_athlete(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    if not (await ents.for_coach(session, coach)).can_create_plan:
        await message.answer(RENEW)
        return
    await _pick_athlete(message, session, coach.id, 0)


async def _pick_athlete(target, session, coach_id, page):
    rows, total = await ps.coach_athletes(session, coach_id, offset=page * PER_PAGE, limit=PER_PAGE)
    if not total:
        await show(target, "هنوز ورزشکار ثبت‌شده‌ای ندارید.\nاز «" + M.C_BUILD_STANDALONE +
                   "» استفاده کنید و نام ورزشکار را روی خود برنامه وارد کنید؛ برای ورزشکار دارای حساب هم "
                   "از «ورزشکاران من ← کدهای دعوت» دعوت‌نامه بسازید.")
        return
    buttons = [[btn(a.user.full_name or str(a.user.telegram_id), f"bld:new:{a.id}")] for a in rows]
    buttons.append(pager("bld:pl", page, total))
    await show(target, "برنامه برای کدام ورزشکار ساخته شود؟", kb([b for b in buttons if b]))


@router.callback_query(F.data == "bld:standalone")
async def build_standalone_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    if not (await ents.for_coach(session, coach)).can_create_plan:
        await cb.answer(RENEW, show_alert=True)
        return
    await _start(cb, session, state, coach, None)
    await cb.answer()


@router.callback_query(F.data.startswith("bld:pick:"))
async def build_pick_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    if not (await ents.for_coach(session, coach)).can_create_plan:
        await cb.answer(RENEW, show_alert=True)
        return
    await _pick_athlete(cb, session, coach.id, arg(cb, 2))
    await cb.answer()


@router.callback_query(F.data.startswith("bld:pl:"))
async def pick_page(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _pick_athlete(cb, session, (await current_coach(session, auth)).id, arg(cb, 2))


@router.callback_query(F.data.startswith("bld:new:"))
async def new_for_athlete(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    if not (await ents.for_coach(session, coach)).can_create_plan:
        await cb.answer(RENEW, show_alert=True)
        return
    if await ps.athlete_of_coach(session, coach.id, arg(cb, 2)) is None:
        await cb.answer("ورزشکار پیدا نشد.", show_alert=True)
        return
    await _start(cb, session, state, coach, arg(cb, 2))


# ======================= انتخاب حرکت (چندتایی) =======================
async def _picker(target, session, p: Program, g: int, page: int, *, q: str | None = None,
                  intro: bool = False, toast: str | None = None, eq: str | None = None, sid: int = 0):
    sid = _pick_sid(p, sid)
    if sid is None:
        await _program_screen(target, session, p)
        return
    eq = eq if eq in es.EQUIPMENT_FA else None
    if g == GROUP_SEARCH and q:
        rows, total = await es.search(session, query=q, equipment=eq, offset=page * PER_PAGE, limit=PER_PAGE)
        label = f"نتایج «{esc(q)}»"
    elif 0 <= g < len(G):
        rows, total = await es.search(session, group=G[g], equipment=eq, offset=page * PER_PAGE, limit=PER_PAGE)
        label = esc(G[g])
    else:
        g = GROUP_ALL
        rows, total = await es.search(session, equipment=eq, offset=page * PER_PAGE, limit=PER_PAGE)
        label = "همه‌ی حرکات"
    if eq:
        label += f" · 🧰 {es.EQUIPMENT_FA[eq]}"
    sel, n, pid, x = ps.selected_ids(p, sid or None), len(ps.session_items(p, sid or None)), p.id, _sfx(sid)
    buttons = []
    for e in rows:
        row = [btn(f"{'✅' if e.id in sel else '▫️'} {e.name}  {es.media_badges(e)}".rstrip(),
                   f"pk:t:{pid}:{e.id}:{g}:{page}{x}")]
        if e.has_media:
            row.append(btn("👁", f"pk:pv:{pid}:{e.id}:{g}:{page}{x}"))
        buttons.append(row)
    # دسته‌بندی‌ها همیشه در دسترس‌اند تا مربی بدون جستجو دسته را عوض کند
    chip = []
    for i, name in enumerate(G):
        chip.append(btn(("• " if (0 <= g < len(G) and G[g] == name) else "") + name, f"pk:v:{pid}:{i}:0{x}"))
    buttons += [chip[i:i + 3] for i in range(0, len(chip), 3)]
    nav = []
    if page > 0:
        nav.append(btn("◀️ قبلی", f"pk:v:{pid}:{g}:{page - 1}{x}"))
    if (page + 1) * PER_PAGE < total:
        nav.append(btn("بعدی ▶️", f"pk:v:{pid}:{g}:{page + 1}{x}"))
    buttons.append(nav)
    buttons.append([btn("🗂 گروه‌ها", f"pk:G:{pid}{x}"), btn("🔍 جستجو", f"pk:s:{pid}{x}")])
    buttons.append([btn("🧰 تجهیزات", f"pk:E:{pid}{x}")] + ([btn("✖️ حذف فیلتر", f"pk:ec:{pid}{x}")] if eq else []))
    title = "انتخاب حرکت"
    if sid:
        day = ps.day_of(p, sid)
        title = esc(ps.session_label(_number(p, sid), day))
        buttons.append([btn(f"✅ پایان این جلسه ({n})", f"bld:s:{pid}:{sid}:0")])
        buttons.append([btn("📋 همه‌ی جلسه‌ها", f"bld:o:{pid}:0")])
    elif _building(p):
        if n:
            buttons.append([btn(f"✅ تأیید و ذخیره ({n})", f"bld:ok:{pid}")])
        buttons.append([btn("✖️ انصراف", f"bld:cx:{pid}")])
    else:
        buttons.append([btn(f"✅ پایان انتخاب ({n})", f"bld:o:{pid}:0")])
    hint = "\nبرای افزودن یا حذف، روی هر حرکت بزنید.  🎞 = GIF آموزشی  👁 = لینک ویدئو" if intro else ""
    text = (f"<b>{title}</b> · {label}\nانتخاب‌شده: <b>{n}</b> حرکت{hint}" if total
            else f"<b>{title}</b> · {label}\nحرکتی پیدا نشد.\nانتخاب‌شده: <b>{n}</b> حرکت")
    await show(target, text, kb([b for b in buttons if b]), toast)


@router.callback_query(F.data.startswith("pk:v:"))
async def picker_view(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if r:
        g, data = arg(cb, 3), await state.get_data()
        q = data.get("q") if g == GROUP_SEARCH else None
        await _picker(cb, session, r[1], g, arg(cb, 4), q=q, eq=data.get("eq"), sid=arg(cb, 5))


@router.callback_query(F.data.startswith("pk:pv:"))
async def picker_preview(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot,
                         files: LocalStorage):
    """پیش‌نمایش رسانه‌ی واقعی حرکت بدون افزودن/تغییر برنامه."""
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    ex = await es.get_central(session, arg(cb, 3))
    if ex is None:
        await cb.answer("این حرکت دیگر در کتابخانه نیست.", show_alert=True)
        return
    await cb.answer("در حال ارسال پیش‌نمایش…")
    await send_exercise_media(bot, files, cb.message.chat.id, ex)


@router.callback_query(F.data.startswith("pk:t:"))
async def picker_toggle(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if not r:
        return
    _, p = r
    ex = await es.get_central(session, arg(cb, 3))
    if ex is None:
        await cb.answer("این حرکت دیگر در کتابخانه نیست.", show_alert=True)
        return
    sid = _pick_sid(p, arg(cb, 6))
    if sid is None:
        await cb.answer("این جلسه دیگر وجود ندارد.", show_alert=True)
        return
    try:
        added = await ps.toggle_exercise(session, p, ex, sid or None)
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    if not await _save_edit(session, p, cb):
        return
    g, data = arg(cb, 4), await state.get_data()
    q = data.get("q") if g == GROUP_SEARCH else None
    await _picker(cb, session, p, g, arg(cb, 5), q=q, eq=data.get("eq"), toast="✅ اضافه شد" if added else "حذف شد",
                  sid=sid)


@router.callback_query(F.data.startswith("pk:G:"))
async def picker_groups(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    pid, x = r[1].id, _sfx(arg(cb, 3))
    rows = [[btn("📚 همه‌ی حرکات", f"pk:v:{pid}:{GROUP_ALL}:0{x}")]]
    for i in range(0, len(G), 2):
        rows.append([btn(G[j], f"pk:v:{pid}:{j}:0{x}") for j in (i, i + 1) if j < len(G)])
    rows.append([btn("⬅️ بازگشت", f"pk:v:{pid}:{GROUP_ALL}:0{x}")])
    await show(cb, "گروه عضلانی را انتخاب کنید:", kb(rows))


@router.callback_query(F.data.startswith("pk:E:"))
async def picker_equipment(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    pid, keys, x = r[1].id, es.EQUIPMENT_KEYS, _sfx(arg(cb, 3))
    rows = [[btn(es.EQUIPMENT_FA[keys[j]], f"pk:es:{pid}:{j}{x}") for j in (i, i + 1) if j < len(keys)]
            for i in range(0, len(keys), 2)]
    rows.append([btn("⬅️ بازگشت", f"pk:v:{pid}:{GROUP_ALL}:0{x}")])
    await show(cb, "🧰 تجهیزاتِ موردنظر را انتخاب کنید (با گروه و جستجو ترکیب می‌شود):", kb(rows))


@router.callback_query(F.data.startswith("pk:es:"))
async def picker_equipment_set(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    i = arg(cb, 3, -1)
    if not r or not 0 <= i < len(es.EQUIPMENT_KEYS):
        return
    await state.update_data(eq=es.EQUIPMENT_KEYS[i], program_id=r[1].id)
    await _picker(cb, session, r[1], GROUP_ALL, 0, eq=es.EQUIPMENT_KEYS[i], sid=arg(cb, 4))


@router.callback_query(F.data.startswith("pk:ec:"))
async def picker_equipment_clear(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if r:
        await state.update_data(eq=None)
        await _picker(cb, session, r[1], GROUP_ALL, 0, sid=arg(cb, 3))


@router.callback_query(F.data.startswith("pk:s:"))
async def picker_search_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if r:
        await state.set_state(CoachStates.ex_search)
        await state.update_data(program_id=r[1].id, sid=arg(cb, 3))
        await show(cb, "🔍 بخشی از نام حرکت را بفرستید (مثلاً «اسکات»):",
                   kb([[btn("⬅️ بازگشت", f"pk:v:{r[1].id}:{GROUP_ALL}:0{_sfx(arg(cb, 3))}")]]))


@router.message(CoachStates.ex_search, F.text)
async def picker_search_run(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    r = await _editable(message, session, auth, data.get("program_id", 0))
    if not r:
        await state.clear()
        return
    q = " ".join(message.text.split())[:60]
    eq = data.get("eq")
    _, total = await es.search(session, query=q, equipment=eq, limit=1)
    if not total:
        await message.answer(f"چیزی برای «{esc(q)}» پیدا نشد؛ عبارت دیگری بفرستید یا «بازگشت» را بزنید.",
                             reply_markup=kb([[btn("⬅️ بازگشت", f"pk:v:{r[1].id}:{GROUP_ALL}:0{_sfx(data.get('sid', 0))}")]]))
        return
    await state.set_state(None)  # q در دیتای FSM می‌ماند تا صفحه‌بندی نتایج کار کند
    await state.update_data(q=q)
    await _picker(message, session, r[1], GROUP_SEARCH, 0, q=q, eq=eq, sid=data.get("sid", 0))


# ======================= صفحه‌ی برنامه (مرور) =======================
async def _program_screen(target, session, p: Program, page: int = 0, notice: str = ""):
    athlete = await session.get(Athlete, p.athlete_id) if p.athlete_id is not None else None
    if p.days:
        await _sessions_screen(target, p, athlete, notice)
        return
    n = len(p.items)
    page = min(max(page, 0), max(0, math.ceil(n / ITEMS_PER_PAGE) - 1))
    chunk = p.items[page * ITEMS_PER_PAGE:(page + 1) * ITEMS_PER_PAGE]
    pid = p.id
    nums = [btn(str(page * ITEMS_PER_PAGE + i), f"bld:i:{pid}:{it.id}") for i, it in enumerate(chunk, 1)]
    rows = [nums[i:i + 4] for i in range(0, len(nums), 4)]
    rows.append(pager(f"bld:o:{pid}", page, n, ITEMS_PER_PAGE))
    rows.append([btn("➕ افزودن حرکت", f"pk:v:{pid}:{GROUP_ALL}:0")])
    if n:
        rows.append([btn("➕ افزودن جلسه‌ی دیگر", f"bld:sa:{pid}")])
    rows += _footer(p, athlete)
    if _building(p):
        hint = "\n\n<i>برای تنظیم ست/تکرار/استراحت/توضیحات (اختیاری) یا جابه‌جایی، روی شماره‌ی حرکت بزنید؛ سپس «تأیید و ذخیره».</i>" if n else ""
    else:
        hint = "\n\n<i>برای ویرایش جزئیات یک حرکت روی شماره‌ی آن بزنید.</i>" if n else ""
    who = _athlete_line(p, athlete)
    head = f"<b>{esc(p.title) if ps.is_named(p) else 'برنامه‌ی جدید'}</b> — {STATUS_LABEL[p.status]}\n{who}"
    if p.notes:
        head += f"{esc(p.notes)}\n"
    head += f"<i>{n} حرکت</i>" + (f" · صفحه {page + 1}/{math.ceil(n / ITEMS_PER_PAGE)}" if n > ITEMS_PER_PAGE else "")
    body = items_block(chunk, page * ITEMS_PER_PAGE + 1)
    await show(target, (f"{notice}\n\n" if notice else "") + f"{head}\n\n{body}{hint}", kb([r for r in rows if r]))


def _athlete_line(p: Program, athlete=None) -> str:
    """خط اطلاعات ورزشکار برای سرصفحه‌ی برنامه."""
    name = ps.athlete_display(p, athlete)
    if not name:
        who = "📄 بدون ورزشکار"
    else:
        extra = []
        if p.athlete_weight:
            extra.append(f"وزن: {esc(p.athlete_weight)}")
        if p.athlete_height:
            extra.append(f"قد: {esc(p.athlete_height)}")
        who = f"👤 ورزشکار: {esc(name)}" + (f" ({' · '.join(extra)})" if extra else "")
    if p.athlete_notes:
        who += f"\n📝 {esc(p.athlete_notes[:200])}"
    return who


def _footer(p: Program, athlete) -> list:
    """دکمه‌های کلِ برنامه؛ مشترک بین برنامه‌ی تک‌جلسه‌ای و فهرست جلسه‌ها."""
    pid, rows = p.id, []
    if _building(p):
        rows.append([btn("👤 اطلاعات ورزشکار (نام/وزن/قد)", f"bld:ai:{pid}")])
        if p.items:
            rows.append([btn("✅ تأیید و ذخیره", f"bld:ok:{pid}")])
        rows.append([btn("✖️ انصراف و حذف پیش‌نویس", f"bld:cx:{pid}")])
        return rows
    rows += exports.export_rows("exp", pid, p.athlete_id is not None)
    if athlete and p.status == ProgramStatus.DRAFT:
        rows.append([btn("📣 انتشار برای ورزشکار", f"bld:pub:{pid}")])
    rows.append([btn("👤 اطلاعات ورزشکار", f"bld:ai:{pid}"), btn("📄 کپی برنامه", f"bld:cp:{pid}")])
    rows.append([btn("✏️ نام و توضیحات", f"bld:tt:{pid}")])
    rows.append([btn("🗑 حذف پیش‌نویس", f"bld:cx:{pid}")] if p.status == ProgramStatus.DRAFT
                else [btn("📦 بایگانی", f"bld:ar:{pid}")])
    return rows


async def _sessions_screen(target, p: Program, athlete, notice: str = ""):
    rows, lines = [], []
    for n, day, items in ps.sessions(p, with_empty=True):
        label = ps.session_label(n, day)
        mark = "✅" if items else "⚠️"
        rows.append([btn(f"{mark} {label} ({len(items)} حرکت)", f"bld:s:{p.id}:{day.id}:0")])
        lines.append(f"{mark} <b>{esc(label)}</b> — {len(items)} حرکت")
    rows.append([btn("➕ افزودن جلسه", f"bld:sa:{p.id}")])
    rows += _footer(p, athlete)
    who = _athlete_line(p, athlete)
    head = f"<b>{esc(p.title)}</b> — {STATUS_LABEL[p.status]}\n{who}"
    if p.notes:
        head += f"\n{esc(p.notes[:500])}"
    text = f"{head}\n\n" + "\n".join(lines) + "\n\n<i>هر جلسه را باز کنید و حرکاتش را بچینید.</i>"
    await show(target, (f"{notice}\n\n" if notice else "") + text, kb(rows))


async def _session_screen(target, p: Program, sid: int, page: int = 0, notice: str = "", toast: str | None = None):
    day = ps.day_of(p, sid)
    items = ps.session_items(p, sid)
    n, pid = len(items), p.id
    page = min(max(page, 0), max(0, math.ceil(n / ITEMS_PER_PAGE) - 1))
    chunk = items[page * ITEMS_PER_PAGE:(page + 1) * ITEMS_PER_PAGE]
    nums = [btn(str(page * ITEMS_PER_PAGE + i), f"bld:i:{pid}:{it.id}") for i, it in enumerate(chunk, 1)]
    rows = [nums[i:i + 4] for i in range(0, len(nums), 4)]
    rows.append(pager(f"bld:s:{pid}:{sid}", page, n, ITEMS_PER_PAGE))
    rows.append([btn("➕ افزودن حرکت", f"pk:v:{pid}:{GROUP_ALL}:0:{sid}")])
    rows.append([btn("✏️ نام جلسه", f"bld:st:{pid}:{sid}"), btn("📝 راهنمای جلسه", f"bld:sn:{pid}:{sid}")])
    rows.append([btn("🗑 حذف این جلسه", f"bld:sd:{pid}:{sid}")])
    nxt = _number(p, sid)      # جلسه‌ی بعدی (در صورت وجود)
    if nxt < len(p.days):
        rows.append([btn("➡️ جلسه‌ی بعد", f"bld:s:{pid}:{p.days[nxt].id}:0")])
    rows.append([btn("📋 همه‌ی جلسه‌ها", f"bld:o:{pid}:0")])
    head = f"<b>{esc(ps.session_label(_number(p, sid), day))}</b> — {n} حرکت"
    if day.notes:
        head += f"\n<i>{esc(day.notes)}</i>"
    text = f"{head}\n\n{items_block(chunk, page * ITEMS_PER_PAGE + 1)}"
    await show(target, (f"{notice}\n\n" if notice else "") + text, kb([r for r in rows if r]), toast)


async def _session_of_cb(cb: CallbackQuery, session, auth, *, mutate: bool = False) -> tuple[Program, int] | None:
    r = await (_editable_mut if mutate else _editable)(cb, session, auth, arg(cb, 2))
    if not r:
        return None
    sid = arg(cb, 3)
    if not any(d.id == sid for d in r[1].days):
        await cb.answer("این جلسه دیگر وجود ندارد.", show_alert=True)
        return None
    return r[1], sid


@router.callback_query(F.data.startswith("bld:ns:"))
async def choose_session_count(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    p = r[1]
    try:
        await ps.set_session_count(session, p, arg(cb, 3))
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    if p.days:
        await _program_screen(cb, session, p)
    else:   # تک‌جلسه‌ای: مثل قبل مستقیم انتخاب حرکت
        await _picker(cb, session, p, GROUP_ALL, 0, intro=True)


@router.callback_query(F.data.startswith("bld:s:"))
async def session_open(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    found = await _session_of_cb(cb, session, auth)
    if found:
        await _session_screen(cb, *found, page=arg(cb, 4))


@router.callback_query(F.data.startswith("bld:sa:"))
async def session_add(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if not r:
        return
    try:
        day = await ps.add_session(session, r[1])
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    if not await _save_edit(session, r[1], cb):
        return
    await _session_screen(cb, r[1], day.id, toast="جلسه اضافه شد")


@router.callback_query(F.data.startswith(("bld:st:", "bld:sn:")))
async def session_text_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    found = await _session_of_cb(cb, session, auth, mutate=True)
    if not found:
        return
    p, sid = found
    title = cb.data.startswith("bld:st:")
    await state.set_state(CoachStates.session_title if title else CoachStates.session_notes)
    await state.update_data(program_id=p.id, sid=sid)
    rows = [[btn("🧹 حذف متن فعلی", f"bld:sx:{p.id}:{sid}:{int(title)}")], [btn("⬅️ انصراف", f"bld:s:{p.id}:{sid}:0")]]
    ask = ("نام این جلسه را بفرستید (مثلاً «تمرین پا» یا «بالاتنه»):" if title else
           "راهنمای این جلسه را بنویسید؛ مثلاً چه زمانی و چگونه انجام شود:")
    await show(cb, ask, kb(rows))


@router.callback_query(F.data.startswith("bld:sx:"))
async def session_text_clear(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    found = await _session_of_cb(cb, session, auth, mutate=True)
    if found:
        p, sid = found
        await ps.set_session(session, p, sid, **({"title": ""} if arg(cb, 4) == 1 else {"notes": None}))
        if not await _save_edit(session, p, cb):
            return
        await _session_screen(cb, p, sid)


@router.message(StateFilter(CoachStates.session_title, CoachStates.session_notes), F.text)
async def session_text_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    title = await state.get_state() == CoachStates.session_title.state
    r = await _editable(message, session, auth, data.get("program_id", 0))
    if not r:
        await state.clear()
        return
    p, sid = r[1], data.get("sid", 0)
    limit = ps.SESSION_TITLE_MAX if title else ps.NOTES_MAX
    if len(message.text.strip()) > limit:
        await message.answer(f"متن بلند است؛ حداکثر {limit} نویسه.")
        return
    await state.clear()
    try:
        await ps.set_session(session, p, sid, **({"title": message.text} if title else {"notes": message.text}))
    except ps.ProgramError as exc:
        await message.answer(str(exc))
        return
    if not await _save_edit(session, p, message):
        return
    await _session_screen(message, p, sid, notice="✅ ذخیره شد.")


@router.callback_query(F.data.startswith("bld:sd:"))
async def session_delete_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    found = await _session_of_cb(cb, session, auth, mutate=True)
    if found:
        p, sid = found
        n = len(ps.session_items(p, sid))
        await show(cb, f"این جلسه و {n} حرکت آن حذف شود؟",
                   kb([[btn("🗑 بله، حذف", f"bld:sdy:{p.id}:{sid}"), btn("⬅️ انصراف", f"bld:s:{p.id}:{sid}:0")]]))


@router.callback_query(F.data.startswith("bld:sdy:"))
async def session_delete(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    found = await _session_of_cb(cb, session, auth, mutate=True)
    if not found:
        return
    try:
        await ps.remove_session(session, *found)
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    if not await _save_edit(session, found[0], cb):
        return
    await _program_screen(cb, session, found[0], notice="🗑 جلسه حذف شد.")


@router.callback_query(F.data.startswith("bld:o:"))
async def open_program(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    r = await _editable(cb, session, auth, arg(cb, 2))
    if r:
        await _program_screen(cb, session, r[1], arg(cb, 3))


# ======================= جزئیات هر حرکت (همه اختیاری) =======================
async def _item_screen(target, session, p: Program, item_id: int, toast: str | None = None):
    try:
        it = ps.item_of(p, item_id)
    except ps.ProgramError:
        await show(target, "حرکت پیدا نشد.", kb([[btn("⬅️ فهرست", f"bld:o:{p.id}:0")]]))
        return
    sid = _sid_of(p, item_id)
    items = ps.session_items(p, sid or None)
    idx = next(i for i, x in enumerate(items) if x.id == item_id)
    n, pid = len(items), p.id
    lines = [f"<b>{idx + 1} / {n} · {esc(it.exercise_name)}</b>{media_marks(it)}"]
    d = details_text(it)
    lines.append(esc(d) if d else "<i>جزئیات اختیاری است؛ می‌توانید خالی بگذارید.</i>")
    if it.notes:
        lines.append(f"📝 {esc(it.notes)}")
    rows = []
    for j in (0, 3):
        rows.append([btn(("✓ " if (it.sets, it.reps) == (s, r) else "") + f"{s}×{r}", f"bld:ip:{pid}:{it.id}:{k}")
                     for k, (s, r) in enumerate(PRESETS[j:j + 3], j)])
    rows.append([btn(("✓ " if it.rest_seconds == s else "") + f"⏱ {s}", f"bld:ir:{pid}:{it.id}:{s}") for s in RESTS])
    rows.append([btn("✏️ توضیحات دلخواه", f"bld:in:{pid}:{it.id}")] +
                ([btn("🧹 پاک‌کردن جزئیات", f"bld:ic:{pid}:{it.id}")] if (d or it.notes) else []))
    if it.exercise is not None and it.exercise.has_media:
        rows.append([btn("▶️ نمایش آموزش", f"bld:md:{pid}:{it.id}")])
    rows.append([btn("⬆️", f"bld:mv:{pid}:{it.id}:0"), btn("⬇️", f"bld:mv:{pid}:{it.id}:1"),
                 btn("🗑 حذف حرکت", f"bld:rx:{pid}:{it.id}")])
    nav = []
    if idx > 0:
        nav.append(btn("◀️ قبلی", f"bld:i:{pid}:{items[idx - 1].id}"))
    if idx < n - 1:
        nav.append(btn("بعدی ▶️", f"bld:i:{pid}:{items[idx + 1].id}"))
    rows.append(nav)
    back = f"bld:s:{pid}:{sid}:{idx // ITEMS_PER_PAGE}" if sid else f"bld:o:{pid}:{idx // ITEMS_PER_PAGE}"
    rows.append([btn("⬅️ بازگشت به فهرست", back)])
    lines.append("\n<i>ست×تکرار و استراحت را با یک ضربه انتخاب کنید (ضربه‌ی دوباره = پاک‌شدن).</i>")
    await show(target, "\n".join(lines), kb([r for r in rows if r]), toast)


@router.callback_query(F.data.startswith("bld:i:"))
async def item_open(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    r = await _editable(cb, session, auth, arg(cb, 2))
    if r:
        await _item_screen(cb, session, r[1], arg(cb, 3))


@router.callback_query(F.data.startswith("bld:ip:"))
async def item_preset(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if not r:
        return
    k = arg(cb, 4, -1)
    if not 0 <= k < len(PRESETS):
        await cb.answer("نامعتبر", show_alert=True)
        return
    p, s_r = r[1], PRESETS[k]
    try:
        it = ps.item_of(p, arg(cb, 3))
        same = (it.sets, it.reps) == s_r
        await ps.update_item(session, p, it.id, sets=None if same else s_r[0], reps=None if same else s_r[1])
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    if not await _save_edit(session, p, cb):
        return
    await _item_screen(cb, session, p, it.id)


@router.callback_query(F.data.startswith("bld:ir:"))
async def item_rest(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if not r:
        return
    sec, p = arg(cb, 4), r[1]
    try:
        it = ps.item_of(p, arg(cb, 3))
        await ps.update_item(session, p, it.id, rest_seconds=None if it.rest_seconds == sec else sec)
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    if not await _save_edit(session, p, cb):
        return
    await _item_screen(cb, session, p, it.id)


@router.callback_query(F.data.startswith("bld:ic:"))
async def item_clear(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if r:
        try:
            await ps.update_item(session, r[1], arg(cb, 3), sets=None, reps=None, rest_seconds=None, notes=None)
        except ps.ProgramError as exc:
            await cb.answer(str(exc), show_alert=True)
            return
        if not await _save_edit(session, r[1], cb):
            return
        await _item_screen(cb, session, r[1], arg(cb, 3), toast="جزئیات پاک شد")


@router.callback_query(F.data.startswith("bld:in:"))
async def item_notes_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if r:
        await state.set_state(CoachStates.item_notes)
        await state.update_data(program_id=r[1].id, item_id=arg(cb, 3))
        await show(cb, "✏️ هر توضیحی که می‌خواهید بنویسید؛ مثلاً «سه ست دوازده‌تایی» یا «4x15 با ۳۰ ثانیه استراحت».\n"
                       "متن شما <b>دقیقاً همان‌طور</b> ذخیره و در خروجی‌ها نمایش داده می‌شود.",
                   kb([[btn("⬅️ انصراف", f"bld:i:{r[1].id}:{arg(cb, 3)}")]]))


@router.message(CoachStates.item_notes, F.text)
async def item_notes_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    r = await _editable(message, session, auth, data.get("program_id", 0))
    if not r:
        await state.clear()
        return
    text = message.text.strip()
    if len(text) > ps.ITEM_NOTES_MAX:
        await message.answer(f"متن بلند است ({len(text)} نویسه)؛ حداکثر {ps.ITEM_NOTES_MAX} نویسه. کوتاه‌تر بفرستید.")
        return
    try:
        await ps.update_item(session, r[1], data["item_id"], notes=text)
    except ps.ProgramError as exc:
        await message.answer(str(exc))
        await state.clear()
        return
    await state.clear()
    if not await _save_edit(session, r[1], message):
        return
    await _item_screen(message, session, r[1], data["item_id"])


@router.callback_query(F.data.startswith("bld:mv:"))
async def item_move(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if not r:
        return
    try:
        moved = await ps.move_item(session, r[1], arg(cb, 3), -1 if arg(cb, 4) == 0 else 1)
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    if not moved:
        await cb.answer("بیشتر از این جابه‌جا نمی‌شود.")
        return
    if not await _save_edit(session, r[1], cb):
        return
    await _item_screen(cb, session, r[1], arg(cb, 3), toast="جابه‌جا شد")


@router.callback_query(F.data.startswith("bld:rx:"))
async def item_remove(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if not r:
        return
    p, item_id = r[1], arg(cb, 3)
    sid = _sid_of(p, item_id)
    page = next((i for i, it in enumerate(ps.session_items(p, sid or None)) if it.id == item_id), 0) // ITEMS_PER_PAGE
    try:
        await ps.remove_item(session, p, item_id)
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    if not await _save_edit(session, p, cb):
        return
    if sid:
        await _session_screen(cb, p, sid, page, notice="🗑 حرکت حذف شد.")
    else:
        await _program_screen(cb, session, p, page, notice="🗑 حرکت حذف شد.")


@router.callback_query(F.data.startswith("bld:md:"))
async def item_media(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot, files: LocalStorage):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    try:
        it = ps.item_of(r[1], arg(cb, 3))
    except ps.ProgramError:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    if it.exercise is None:
        await cb.answer("آموزشی ثبت نشده.", show_alert=True)
        return
    await send_exercise_media(bot, files, cb.message.chat.id, it.exercise)
    await cb.answer()


# ======================= اطلاعات ورزشکار / کپی برنامه =======================
@router.callback_query(F.data.startswith("bld:ai:"))
async def athlete_info_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if not r:
        return
    p = r[1]
    await state.set_state(CoachStates.athlete_info)
    await state.update_data(program_id=p.id)
    cur = _athlete_line(p, await ps.athlete_of_program(session, p))
    rows = [[btn("⬅️ انصراف", f"bld:o:{p.id}:0")]]
    if p.athlete_name or p.athlete_weight or p.athlete_height:
        rows.insert(0, [btn("🧹 پاک‌کردن وزن/قد/توضیح", f"bld:aix:{p.id}")])
    await show(cb, f"<b>👤 اطلاعات ورزشکار</b>\n{cur}\n\nنام ورزشکار را در <b>خط اول</b>، وزن را خط دوم، "
                   "قد را خط سوم و توضیح دلخواه را در خط‌های بعدی بنویسید.\n"
                   "<i>وزن، قد و توضیح اختیاری‌اند. هر ویرایش برنامه‌ی ذخیره‌شده ۱ اعتبار می‌خواهد.</i>",
               kb(rows))


@router.callback_query(F.data.startswith("bld:aix:"))
async def athlete_info_clear(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if r:
        await ps.set_athlete_info(session, r[1], weight="", height="", notes="")
        if not await _save_edit(session, r[1], cb):
            return
        await _program_screen(cb, session, r[1], notice="مشخصات اضافه پاک شد.")


@router.message(CoachStates.athlete_info, F.text)
async def athlete_info_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    r = await _editable(message, session, auth, data.get("program_id", 0))
    if not r:
        await state.clear()
        return
    p = r[1]
    parts = [x.strip() for x in (message.text or "").replace("|", "\n").splitlines()]
    parts += [""] * max(0, 4 - len(parts))
    name, weight, height = parts[0], parts[1], parts[2]
    notes = "\n".join(parts[3:]).strip()
    if len(name) < 2:
        await message.answer("نام ورزشکار را در خط اول بنویسید (حداقل ۲ نویسه).")
        return
    try:
        await ps.update_athlete_info(session, p, name=name, weight=weight, height=height, notes=notes,
                                     charge=False)
    except ps.ProgramError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}")
        return
    await state.clear()
    saved = await _save_edit(session, p, message)
    if not saved:
        return
    note = "✅ اطلاعات ورزشکار ذخیره شد." + (" (۱ اعتبار مصرف شد)" if not _building(p) else "")
    await _program_screen(message, session, p, 0, notice=note)


@router.callback_query(F.data.startswith("bld:cp:"))
async def copy_program(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    try:
        new_p = await ps.copy_plan(session, r[0].id, r[1])
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await _program_screen(cb, session, new_p, 0,
                          notice="📄 کپی ساخته شد. نام ورزشکار را عوض کنید و «تأیید و ذخیره» را بزنید "
                                 "(کپی برای ورزشکار دیگر ۱ اعتبار مصرف می‌کند).")


# ======================= تأیید → نام → توضیحات → خروجی =======================
@router.callback_query(F.data.startswith("bld:ok:"))
async def confirm(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    """تأیید و ذخیره‌ی برنامه؛ سپس صفحه‌ی انتخاب قالب خروجی. هیچ فایلی خودکار ساخته نمی‌شود."""
    await state.clear()
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    p = r[1]
    if p.athlete_id is None and len((p.athlete_name or "").strip()) < 2:
        await cb.answer("ابتدا از دکمه‌ی «👤 اطلاعات ورزشکار» نام ورزشکار را ثبت کنید.", show_alert=True)
        return
    try:
        await ps.complete(session, p)
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    plan_links.touch(p)
    await _export_screen(cb, session, p)


async def _export_screen(target, session, p: Program):
    rows = exports.export_rows("exp", p.id, p.athlete_id is not None)
    if p.athlete_id is not None and p.status == ProgramStatus.DRAFT:
        rows.append([btn("📣 انتشار برای ورزشکار", f"bld:pub:{p.id}")])
    rows.append([btn("⏭ فعلاً خروجی نمی‌خواهم", f"bld:o:{p.id}:0")])
    await show(target, f"✅ برنامه‌ی <b>{esc(p.title)}</b> ذخیره شد ({f'{len(p.days)} جلسه، ' if p.days else ''}{len(p.items)} حرکت).\n⏳ برنامه موقتی است: حداکثر ۳۰ روز، یا ۷ روز بدون استفاده؛ سپس برای همیشه حذف می‌شود.\n\n"
                       "خروجی را در چه قالبی می‌خواهید؟\n"
                       "<i>هر زمان خواستید از «برنامه‌های من» هم می‌توانید خروجی بگیرید.</i>", kb(rows))


async def _ask_title(target, state: FSMContext, p: Program):
    await state.set_state(CoachStates.program_title)
    await state.update_data(program_id=p.id)
    rows = []
    if ps.is_named(p):
        rows.append([btn(f"✅ نگه‌داشتن «{p.title[:30]}»", f"bld:kt:{p.id}")])
    if ps.is_building(p):
        rows.append([btn("✖️ انصراف", f"bld:cx:{p.id}")])
        text = "<b>نام برنامه</b> را بفرستید (مثلاً «حجم ۸ هفته‌ای»).\nبعد از آن حرکت‌ها را انتخاب می‌کنید."
    else:
        rows.append(_back_row(p.id))
        text = f"<b>نام برنامه</b> را بفرستید.\nتعداد حرکات: {len(p.items)}"
    await show(target, text, kb(rows))


@router.callback_query(F.data.startswith("bld:tt:"))
async def edit_meta(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if r:
        await _ask_title(cb, state, r[1])


@router.message(CoachStates.program_title, F.text)
async def title_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    r = await _editable(message, session, auth, data.get("program_id", 0))
    if not r:
        await state.clear()
        return
    try:
        await ps.set_title(session, r[1], message.text)
    except ps.ProgramError as exc:
        await message.answer(f"{exc} دوباره بفرستید.")
        return
    if not await _save_edit(session, r[1], message):
        await state.clear()
        return
    await _after_title(message, session, state, r[1])


@router.callback_query(F.data.startswith("bld:kt:"))
async def title_keep(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if r:
        await _after_title(cb, session, state, r[1])


async def _after_title(target, session, state: FSMContext, p: Program):
    """ساخت تازه: مستقیم به انتخاب حرکت. ویرایش برنامه‌ی ذخیره‌شده: پرسش توضیحات (اختیاری)."""
    if ps.is_building(p):
        await state.clear()
        if p.items:
            await _program_screen(target, session, p)
            return
        pid = p.id
        rows = [[btn("۱ جلسه", f"bld:ns:{pid}:1")],
                [btn(f"{str(k).translate(ps._FA)} جلسه", f"bld:ns:{pid}:{k}") for k in (2, 3, 4)],
                [btn(f"{str(k).translate(ps._FA)} جلسه", f"bld:ns:{pid}:{k}") for k in (5, 6, 7)],
                [btn("✖️ انصراف", f"bld:cx:{pid}")]]
        await show(target, "این برنامه چند <b>جلسه‌ی تمرین</b> دارد؟\n"
                           "<i>بعداً هم می‌توانید جلسه اضافه یا حذف کنید.</i>", kb(rows))
    else:
        await _ask_notes(target, state, p)


async def _ask_notes(target, state: FSMContext, p: Program):
    await state.set_state(CoachStates.program_notes)
    await state.update_data(program_id=p.id)
    rows = [[btn("⏭ بدون توضیحات", f"bld:sk:{p.id}")]]
    if p.notes:
        rows.insert(0, [btn("🧹 حذف توضیحات فعلی", f"bld:sc:{p.id}")])
    rows.append(_back_row(p.id))
    await show(target, f"✅ نام: <b>{esc(p.title)}</b>\n\n<b>توضیحات برنامه</b> را بنویسید (اختیاری؛ متن آزاد، "
                       "مثلاً مدت‌زمان پیشنهادی)، یا «بدون توضیحات» را بزنید.", kb(rows))


async def _finish_edit(target, session, p: Program, state: FSMContext):
    """پایان ویرایش نام/توضیحات برنامه‌ی ذخیره‌شده؛ بدون ساخت خروجی."""
    await state.clear()
    msg = target.message if isinstance(target, CallbackQuery) else target
    await _program_screen(msg, session, p, 0, notice="✅ تغییرات ذخیره شد.")


@router.message(CoachStates.program_notes, F.text)
async def notes_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    r = await _editable(message, session, auth, data.get("program_id", 0))
    if not r:
        await state.clear()
        return
    if len(message.text.strip()) > ps.NOTES_MAX:
        await message.answer(f"متن بلند است؛ حداکثر {ps.NOTES_MAX} نویسه.")
        return
    await ps.set_notes(session, r[1], message.text)
    if not await _save_edit(session, r[1], message):
        await state.clear()
        return
    await _finish_edit(message, session, r[1], state)


@router.callback_query(F.data.startswith(("bld:sk:", "bld:sc:")))
async def notes_skip(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    r = await _editable_mut(cb, session, auth, arg(cb, 2))
    if not r:
        return
    if cb.data.startswith("bld:sc:"):
        await ps.set_notes(session, r[1], None)
        if not await _save_edit(session, r[1], cb):
            await state.clear()
            return
    await _finish_edit(cb, session, r[1], state)


# ======================= انتشار / حذف / بایگانی =======================
@router.callback_query(F.data.startswith("bld:pub:"))
async def publish(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot):
    r = await _editable(cb, session, auth, arg(cb, 2))
    if not r:
        return
    _, p = r
    if p.athlete_id is None:
        await cb.answer("این برنامه مستقل است؛ از دکمه‌های PDF، Excel و TXT استفاده کنید.", show_alert=True)
        return
    try:
        await ps.publish(session, p)
    except ps.ProgramError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    athlete = await session.get(Athlete, p.athlete_id)
    await safe_send(bot, athlete.user.telegram_id,
                    f"🏋️ مربی شما برنامه‌ی جدید «{esc(p.title)}» را منتشر کرد.\nاز «{M.T_PROGRAM}» ببینید.")
    await _program_screen(cb, session, p, 0,
                          notice=f"✅ برنامه منتشر شد و به {esc(athlete.user.full_name)} اطلاع داده شد.\n"
                                 "برنامه‌ی فعال قبلی (اگر بود) بایگانی شد و حذف نشده است.")


@router.callback_query(F.data.startswith("bld:cx:"))
async def cancel_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    coach = await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, arg(cb, 2), fresh=True)
    if p is None or p.status != ProgramStatus.DRAFT:
        await cb.answer("فقط پیش‌نویس حذف می‌شود.", show_alert=True)
        return
    await show(cb, f"پیش‌نویس حذف شود؟\n{len(p.items)} حرکت انتخاب‌شده از بین می‌رود.",
               kb([[btn("🗑 بله، حذف شود", f"bld:cxy:{p.id}"), btn("↩️ ادامه‌ی ویرایش", f"bld:o:{p.id}:0")]]))


@router.callback_query(F.data.startswith("bld:cxy:"))
async def cancel_do(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    coach = await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, arg(cb, 2))
    if p is None or p.status != ProgramStatus.DRAFT:
        await cb.answer("فقط پیش‌نویس حذف می‌شود.", show_alert=True)
        return
    await ps.delete_draft(session, p)
    await show(cb, "پیش‌نویس حذف شد. هر زمان خواستید از منو برنامه‌ی جدید بسازید.")


@router.callback_query(F.data.startswith("bld:ar:"))
async def archive(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    coach = await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, arg(cb, 2))
    if p is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await ps.archive(session, p)
    await show(cb, "📦 برنامه بایگانی شد (حذف نشده و قابل مشاهده و خروجی است).")


# ======================= فهرست برنامه‌ها و خروجی =======================
MODES = {0: "همه", 1: "📄 مستقل", 2: "👤 ورزشکاران"}


def _table_cell(text: str, width: int) -> str:
    text = " ".join(str(text or "-").split())
    return text if len(text) <= width else text[:max(1, width - 1)] + "…"


async def _render_programs(target, session, coach_id, athlete_id, mode, page):
    """جدول برنامه‌ها: ورزشکار | برنامه | تاریخ | جلسات | وضعیت + دکمه‌های عملیات هر ردیف."""
    standalone = {0: None, 1: True, 2: False}.get(mode)
    rows, total = await ps.list_for_coach(session, coach_id, athlete_id=athlete_id or None, standalone=standalone,
                                          offset=page * PER_PAGE, limit=PER_PAGE)
    chips = [] if athlete_id else [[btn(("• " if m == mode else "") + label, f"prg:m:{m}:0") for m, label in MODES.items()]]
    if not total:
        await show(target, "برنامه‌ای در این بخش نیست.\nبرای شروع از منو «" + M.C_BUILD_STANDALONE + "» را بزنید.",
                   kb(chips) if chips else None)
        return
    head = f"{'ورزشکار':<12} {'برنامه':<16} {'تاریخ':<10} {'جلسه':<4} وضعیت"
    lines = [head, "─" * 52]
    for p in rows:
        athlete = await ps.athlete_of_program(session, p) if p.athlete_id is not None else None
        who = ps.athlete_display(p, athlete) or "بدون ورزشکار"
        status = STATUS_LABEL.get(p.status, str(p.status))[:2]
        lines.append(f"{_table_cell(who, 12):<12} {_table_cell(p.title, 16):<16} "
                     f"{_table_cell(fmt_date(p.updated_at or p.created_at), 10):<10} "
                     f"{len(p.days) or 1:>4}  {status}")
    buttons = []
    for p in rows:
        buttons.append([btn(f"👁 {p.title}", f"prg:v:{p.id}:0"), btn("✏️", f"bld:ed:{p.id}"),
                        btn("📄", f"bld:cp:{p.id}"), btn("🔗", f"lnk:menu:{p.id}"),
                        btn("🗑", f"lnk:del:{p.id}")])
    buttons.append(pager(f"prg:l:{athlete_id}" if athlete_id else f"prg:m:{mode}", page, total))
    text = (f"<b>برنامه‌ها</b> ({total})\n"
            f"<pre>{esc(chr(10).join(lines))}</pre>\n"
            "👁 مشاهده · ✏️ ویرایش · 📄 کپی · 🔗 لینک · 🗑 حذف\n"
            "<i>خروجی PDF/Excel/TXT/HTML از صفحه‌ی مشاهده‌ی هر برنامه در دسترس است.</i>")
    await show(target, text, kb(chips + [b for b in buttons if b]))


@router.message(F.text.in_({M.C_PROGRAMS, M.C_EXPORT}))
async def programs_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _render_programs(message, session, (await current_coach(session, auth)).id, 0, 0, 0)


@router.callback_query(F.data.startswith("prg:m:"))
async def programs_mode(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _render_programs(cb, session, (await current_coach(session, auth)).id, 0, arg(cb, 2), arg(cb, 3))


@router.callback_query(F.data.startswith("prg:l:"))
async def programs_page(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _render_programs(cb, session, (await current_coach(session, auth)).id, arg(cb, 2), 0, arg(cb, 3))


@router.callback_query(F.data.startswith("prg:v:"))
async def program_view(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    """مشاهده + خروجی؛ برای مربی منقضی هم آزاد است (ویرایش فقط با اشتراک فعال)."""
    coach = await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, arg(cb, 2), fresh=True)
    if p is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    plan_links.touch(p)
    n, page = len(p.items), arg(cb, 3)
    page = min(max(page, 0), max(0, math.ceil(n / ITEMS_PER_PAGE) - 1))
    rows = [pager(f"prg:v:{p.id}", page, n, ITEMS_PER_PAGE)] + exports.export_rows("exp", p.id, p.athlete_id is not None)
    if p.status != ProgramStatus.ARCHIVED:
        rows.append([btn("✏️ ویرایش", f"bld:ed:{p.id}"), btn("📄 کپی", f"bld:cp:{p.id}"),
                     btn("🔗 لینک", f"lnk:menu:{p.id}")])
        rows.append([btn("🗑 حذف برنامه", f"lnk:del:{p.id}")])
    await show(cb, program_text(p, page=page, per=ITEMS_PER_PAGE), kb([r for r in rows if r]))


@router.callback_query(F.data.regexp(r"^exp:(pdf|xlsx|txt|msg|html|htmlsend):\d+$"))
async def export(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, files: LocalStorage):
    """خروجی آفلاین فقط برای مربی پولی و حداکثر یک بار در روز."""
    kind = cb.data.split(":")[1]
    coach = await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, arg(cb, 2), fresh=True)
    if p is None or not p.items:
        await cb.answer("برنامه پیدا نشد یا حرکتی ندارد.", show_alert=True)
        return
    if coach.demo_expires_at is not None and coach.demo_converted_at is None:
        await cb.answer("خروجی آفلاین در دوره‌ی آزمایشی در دسترس نیست. برای دریافت خروجی اشتراک تهیه کنید; "
                        "اشتراک‌کردن آنلاین از طریق لینک عمومی آزاد است.", show_alert=True)
        return
    if not (await ents.for_coach(session, coach)).can_create_plan:
        await cb.answer("برای خروجی آفلاین اشتراک فعال لازم است.", show_alert=True)
        return
    if kind == "htmlsend":
        athlete = await session.get(Athlete, p.athlete_id) if p.athlete_id is not None else None
        if (athlete is None or not athlete.user.is_active
                or not await coach_can_access_athlete(session, auth.user_id, athlete.id)):
            await cb.answer("ارسال به این ورزشکار ممکن نیست.", show_alert=True)
            return
    try:
        quota = await eqs.reserve(session, coach.id, kind)
    except eqs.ExportQuotaError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await cb.answer("در حال آماده‌سازی…")
    try:
        if kind == "htmlsend":
            await exports.send_html_to_athlete(cb.message, session, files, p)
        else:
            await exports.deliver(cb.message, session, files, p, kind)
        await eqs.complete(session, quota)
    except Exception:
        await eqs.fail(session, quota)
        raise


def build_router() -> Router:
    return reusable(router)
