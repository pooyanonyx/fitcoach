"""تجربه‌ی ورزشکار: برنامه، روزها، حرکات و رسانه، ثبت تمرین، اطلاعات مربی."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.database.models import Coach, CoachAthlete, Program, ProgramItem, ProgramStatus, Role
from app.handlers.helpers import arg, btn, current_athlete, kb, pager, reusable, show
from app.handlers import exports
from app.handlers.render import details_text, items_block, nutrition_text, program_text
from app.security.authorization import AuthContext
from app.services import nutrition_service, program_service as ps
from app.services.notification_service import safe_send, send_exercise_media
from app.services.storage import LocalStorage
from app.utils.dates import fmt_date
from app.utils.text import esc

HELP = ("<b>راهنما</b>\n«برنامه تمرینی من»: حرکات برنامه و آموزش تصویری (GIF و لینک ویدئو).\n"
        "بعد از هر جلسه «تمرین انجام شد» را بزنید تا مربی‌تان پیشرفت را ببیند.\n«روزهای تمرین»: سابقه‌ی تمرین‌های شما.\n"
        "با دکمه‌های PDF و Excel فایل برنامه، و با TXT متن آن همراه لینک GIF هر حرکت را می‌گیرید.")
PER = 8


async def _no_program(target):
    await show(target, "هنوز برنامه‌ای از مربی شما منتشر نشده است. وقتی منتشر شود به شما اطلاع می‌دهیم.")


async def _program_home(target, session, athlete, page: int = 0):
    p = await ps.active_for_athlete(session, athlete.id)
    if p is None:
        await _no_program(target)
        return
    nut = await nutrition_service.current(session, p.id)
    has_nut = nutrition_service.has_content(nut)
    if p.days:
        rows = [[btn(f"🏋️ {ps.session_label(n, d)} ({len(items)} حرکت)", f"at:s:{p.id}:{d.id}:0")]
                for n, d, items in ps.sessions(p)]
        if has_nut:
            rows.append([btn("🥗 برنامه‌ی غذایی من", f"at:nut:{p.id}")])
        rows += exports.export_rows("at", p.id)
        text = f"<b>{esc(p.title)}</b>" + (f"\n{esc(p.notes)}" if p.notes else "")
        await show(target, text + "\n\nکدام جلسه را تمرین می‌کنید؟", kb(rows))
        return
    n = len(p.items)
    page = min(max(page, 0), max(0, (n - 1) // PER))
    chunk = p.items[page * PER:(page + 1) * PER]
    rows = [[btn(f"🎬 {page * PER + i}. {it.exercise_name}", f"at:m:{it.id}")]
            for i, it in enumerate(chunk, 1) if it.exercise and it.exercise.has_media]
    rows.append(pager(f"at:p:{p.id}", page, n, PER))
    rows.append([btn("✅ تمرین انجام شد", f"at:done:{p.id}")])
    if has_nut:
        rows.append([btn("🥗 برنامه‌ی غذایی من", f"at:nut:{p.id}")])
    rows += exports.export_rows("at", p.id)
    await show(target, program_text(p, page=page, per=PER), kb([r for r in rows if r]))


async def session_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    a = await current_athlete(session, auth)
    p = await ps.get_for_athlete(session, a.id, arg(cb, 2))
    found = next((s for s in ps.sessions(p) if s[1] is not None and s[1].id == arg(cb, 3)), None) if p else None
    if found is None:
        await cb.answer("این جلسه دیگر در برنامه نیست.", show_alert=True)
        return
    n, day, items = found
    page = min(max(arg(cb, 4), 0), (len(items) - 1) // PER)
    chunk = items[page * PER:(page + 1) * PER]
    rows = [[btn(f"🎬 {page * PER + i}. {it.exercise_name}", f"at:m:{it.id}")]
            for i, it in enumerate(chunk, 1) if it.exercise and it.exercise.has_media]
    rows.append(pager(f"at:s:{p.id}:{day.id}", page, len(items), PER))
    rows.append([btn("✅ این جلسه را انجام دادم", f"at:done:{p.id}:{day.id}")])
    rows.append([btn("📋 همه‌ی جلسه‌ها", "at:home")])
    text = f"<b>{esc(ps.session_label(n, day))}</b>"
    if day.notes:
        text += f"\n<i>{esc(day.notes)}</i>"
    await show(cb, f"{text}\n\n{items_block(chunk, page * PER + 1)}", kb([r for r in rows if r]))


async def program_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _program_home(message, session, await current_athlete(session, auth))


async def home_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _program_home(cb, session, await current_athlete(session, auth))


async def page_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _program_home(cb, session, await current_athlete(session, auth), arg(cb, 3))


async def media(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot, files: LocalStorage):
    a = await current_athlete(session, auth)
    # حرکت فقط از طریق برنامه‌ی منتشرشده‌ی خود ورزشکار در دسترس است
    item = (await session.execute(
        select(ProgramItem).join(Program, Program.id == ProgramItem.program_id)
        .where(ProgramItem.id == arg(cb, 2), Program.athlete_id == a.id, Program.status != ProgramStatus.DRAFT)
    )).scalar_one_or_none()
    if item is None or item.exercise is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    d = details_text(item)
    await send_exercise_media(bot, files, cb.message.chat.id, item.exercise,
                              f"<b>{esc(item.exercise_name)}</b>" + (f" — {esc(d)}" if d else "")
                              + (f"\n<i>{esc(item.notes)}</i>" if item.notes else ""))
    await cb.answer()


async def nutrition_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    a = await current_athlete(session, auth)
    p = await ps.get_for_athlete(session, a.id, arg(cb, 2))
    if p is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    n = await nutrition_service.current(session, p.id)
    await show(cb, nutrition_text(n, title=p.title), kb([[btn("⬅️ بازگشت به برنامه", "at:home")]]))


async def done(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot):
    a = await current_athlete(session, auth)
    p = await ps.get_for_athlete(session, a.id, arg(cb, 2))
    if p is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    found = next((s for s in ps.sessions(p) if s[1] is not None and s[1].id == arg(cb, 3)), None)
    if p.days and found is None:   # دکمه‌ی قدیمی: جلسه را از فهرست انتخاب کند
        await cb.answer("ابتدا جلسه را از برنامه انتخاب کنید.", show_alert=True)
        return
    log = await ps.log_workout(session, a.id, p, *((found[1], ps.session_label(found[0], found[1])) if found else ()))
    await cb.answer("🎉 ثبت شد. دست مریزاد!", show_alert=True)
    coach = await session.get(Coach, p.coach_id)
    await safe_send(bot, coach.user.telegram_id, f"🏁 {esc(a.user.full_name)} تمرین «{esc(log.day_title)}» را انجام داد.")


async def days_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    a = await current_athlete(session, auth)
    logs = await ps.recent_logs(session, a.id)
    lines = [f"• {esc(l.day_title)} — {fmt_date(l.completed_at, True)}" for l in logs]
    await message.answer(f"<b>روزهای تمرین</b>\nکل تمرین‌های ثبت‌شده: {await ps.log_count(session, a.id)}\n\n"
                         + ("\n".join(lines) or "هنوز تمرینی ثبت نشده است."))


async def exercises_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    a = await current_athlete(session, auth)
    p = await ps.active_for_athlete(session, a.id)
    if p is None:
        await _no_program(message)
        return
    rows = [[btn(f"🎬 {it.exercise_name}", f"at:m:{it.id}")] for it in p.items if it.exercise and it.exercise.has_media][:40]
    await message.answer("حرکت‌های برنامه‌ی شما:" if rows else "برای حرکت‌های برنامه‌ی شما هنوز رسانه‌ای ثبت نشده است.",
                         reply_markup=kb(rows) if rows else None)


async def coach_info(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    a = await current_athlete(session, auth)
    coach = (await session.execute(select(Coach).join(CoachAthlete, CoachAthlete.coach_id == Coach.id)
                                   .where(CoachAthlete.athlete_id == a.id))).scalar_one_or_none()
    if coach is None:
        await message.answer("مربی‌ای ثبت نشده است.")
        return
    u = coach.user
    await message.answer(f"<b>مربی شما</b>\n{esc(coach.display_name or u.full_name)}\n" + (f"@{esc(u.username)}" if u.username else ""))


async def export(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, files: LocalStorage):
    a = await current_athlete(session, auth)
    p = await ps.get_for_athlete(session, a.id, arg(cb, 2))
    if p is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    coach = await session.get(Coach, p.coach_id)
    if coach is not None and coach.demo_expires_at is not None and coach.demo_converted_at is None:
        await cb.answer("خروجی آفلاین در دوره‌ی آزمایشی مربی در دسترس نیست.", show_alert=True)
        return
    await cb.answer("در حال آماده‌سازی…")
    await exports.deliver(cb.message, session, files, p, cb.data.split(":")[1])


async def help_(message: Message, state: FSMContext):
    await state.clear()
    await message.answer(HELP)


def build_router() -> Router:
    router = Router(name="athlete_dashboard")
    router.message.filter(RoleFilter(Role.ATHLETE))
    router.callback_query.filter(RoleFilter(Role.ATHLETE))
    router.message.register(program_menu, F.text == M.T_PROGRAM)
    router.message.register(days_menu, F.text == M.T_DAYS)
    router.message.register(exercises_menu, F.text == M.T_EXERCISES)
    router.message.register(coach_info, F.text == M.T_COACH)
    router.message.register(help_, F.text == M.T_HELP)
    router.callback_query.register(home_cb, F.data == "at:home")
    router.callback_query.register(session_cb, F.data.startswith("at:s:"))
    router.callback_query.register(page_cb, F.data.startswith("at:p:"))
    router.callback_query.register(media, F.data.startswith("at:m:"))
    router.callback_query.register(done, F.data.startswith("at:done:"))
    router.callback_query.register(nutrition_cb, F.data.startswith("at:nut:"))
    router.callback_query.register(export, F.data.regexp(r"^at:(pdf|xlsx|txt|msg):\d+$"))
    return router
