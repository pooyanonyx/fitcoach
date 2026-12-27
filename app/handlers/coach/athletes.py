from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.keyboards import menus as M
from app.database.models import CodeKind, CodeStatus
from app.handlers.helpers import PER_PAGE, arg, btn, current_coach, kb, pager, show
from app.security.authorization import AuthContext
from app.services import code_service, program_service as ps
from app.utils.dates import fmt_date
from app.utils.text import esc

router = Router(name="coach_athletes")


async def _render_athletes(target, session, coach_id, page=0):
    rows, total = await ps.coach_athletes(session, coach_id, offset=page * PER_PAGE, limit=PER_PAGE)
    buttons = [[btn(f"🏋️ {a.user.full_name or a.user.telegram_id}", f"ath:d:{a.id}:{page}")] for a in rows]
    buttons.append(pager("ath:l", page, total))
    buttons.append([btn("🎟 کدهای دعوت", "ath:inv:0")])
    await show(target, f"<b>ورزشکاران من</b> ({total})" if total else "هنوز ورزشکاری ندارید. از «🎟 کدهای دعوت» برای ورزشکار دعوت‌نامه بسازید؛ نام ورزشکار را هم می‌توانید مستقیم روی برنامه بنویسید.",
               kb([b for b in buttons if b]))


@router.message(F.text == M.C_ATHLETES)
async def athletes_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _render_athletes(message, session, (await current_coach(session, auth)).id)


@router.callback_query(F.data.startswith("ath:l:"))
async def athletes_page(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _render_athletes(cb, session, (await current_coach(session, auth)).id, arg(cb, 2))


@router.callback_query(F.data.startswith("ath:d:"))
async def athlete_detail(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    coach = await current_coach(session, auth)
    a = await ps.athlete_of_coach(session, coach.id, arg(cb, 2))  # جداسازی داده‌ی مربی‌ها
    if a is None:
        await cb.answer("ورزشکار پیدا نشد.", show_alert=True)
        return
    active = await ps.active_for_athlete(session, a.id)
    logs = await ps.recent_logs(session, a.id, 3)
    text = (f"<b>{esc(a.user.full_name)}</b> (@{esc(a.user.username or '-')})\nعضویت: {fmt_date(a.created_at)}\n"
            f"برنامه‌ی فعال: {esc(active.title) if active else '—'}\nتمرین‌های ثبت‌شده: {await ps.log_count(session, a.id)}")
    if logs:
        text += "\nآخرین‌ها: " + "، ".join(f"{esc(l.day_title)} ({fmt_date(l.completed_at)})" for l in logs)
    await show(cb, text, kb([[btn("➕ ساخت برنامه", f"bld:new:{a.id}"), btn("📋 برنامه‌ها", f"prg:l:{a.id}:0")],
                             [btn("⬅️ بازگشت", f"ath:l:{arg(cb, 3)}")]]))


async def _render_invites(target, session, coach_id, page):
    rows, total = await code_service.list_codes(session, kind=CodeKind.ATHLETE_INVITE, coach_id=coach_id,
                                                offset=page * PER_PAGE, limit=PER_PAGE)
    label = {CodeStatus.ACTIVE: "🟢 فعال", CodeStatus.USED: "✔️ استفاده‌شده", CodeStatus.REVOKED: "🚫 باطل"}
    lines, buttons = [], []
    for r in rows:
        lines.append(f"#{r.id} …{r.hint} | {label[r.status]} | {fmt_date(r.created_at)}")
        if r.status == CodeStatus.ACTIVE:
            buttons.append([btn(f"🚫 ابطال #{r.id}", f"ath:ir:{r.id}:{page}")])
    buttons += [[btn("➕ ساخت کد دعوت جدید", "ath:new")], pager("ath:inv", page, total), [btn("⬅️ بازگشت", "ath:l:0")]]
    await show(target, "<b>کدهای دعوت</b>\n" + ("\n".join(lines) or "کدی ندارید.") +
               "\n\nهر کد یک‌بار برای فعال‌سازی حساب ورزشکار استفاده می‌شود.", kb([b for b in buttons if b]))


@router.callback_query(F.data == "ath:new")
async def invite_new(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot):
    coach = await current_coach(session, auth)
    code = await code_service.create_code(session, kind=CodeKind.ATHLETE_INVITE, created_by_user_id=auth.user_id,
                                          coach_id=coach.id)
    try:
        username = (await bot.me()).username or ""
    except Exception:  # noqa: BLE001
        username = ""
    link = f"https://t.me/{username}?start={code}" if username else ""
    await cb.message.answer(
        f"✅ کد دعوت ورزشکار ساخته شد:\n\n<code>{code_service.display(code)}</code>"
        + (f"\n\nلینک مستقیم:\n{esc(link)}" if link else "")
        + "\n\nورزشکار با /start و این کد (یا لینک) حساب ورزشکار می‌سازد و به فهرست شما اضافه می‌شود.")
    await cb.answer()
    await _render_invites(cb, session, coach.id, 0)


@router.callback_query(F.data.startswith("ath:inv:"))
async def invites(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    await _render_invites(cb, session, (await current_coach(session, auth)).id, arg(cb, 2))


@router.callback_query(F.data.startswith("ath:ir:"))
async def invite_revoke(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    coach = await current_coach(session, auth)
    ok = await code_service.revoke_code(session, arg(cb, 2), auth.user_id, coach_id=coach.id)
    await cb.answer("باطل شد." if ok else "این کد دیگر فعال نیست.", show_alert=not ok)
    await _render_invites(cb, session, coach.id, arg(cb, 3))


def build_router() -> Router:
    from app.handlers.helpers import reusable
    return reusable(router)
