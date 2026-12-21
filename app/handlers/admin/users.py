"""مدیریت کاربران توسط ادمین: فهرست مربی/ورزشکار/فعال‌نشده و فعال‌/غیرفعال‌کردن دسترسی.

غیرفعال‌سازی فقط users.is_active را عوض می‌کند؛ حساب، داده و اشتراک دست نمی‌خورند.
"""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.config import Settings
from app.database.models import Athlete, Coach, CoachAthlete, Role, User
from app.handlers.helpers import PER_PAGE, arg, btn, kb, pager, reusable, show
from app.security.audit import record_audit
from app.security.authorization import INACTIVE, AuthContext
from app.services.notification_service import safe_send
from app.utils.dates import fmt_date
from app.utils.text import esc

router = Router(name="admin_users")
router.message.filter(RoleFilter(Role.ADMIN))
router.callback_query.filter(RoleFilter(Role.ADMIN))

KINDS = {"c": ("مربیان", Role.COACH), "a": ("ورزشکاران", Role.ATHLETE), "n": ("فعال‌نشده", None)}


def _tabs():
    return [btn(title, f"adm:ul:{key}:0") for key, (title, _) in KINDS.items()]


@router.message(F.text == M.A_USERS)
async def users_menu(message: Message, state: FSMContext):
    await state.clear()
    await message.answer("<b>مدیریت کاربران</b>\nکدام گروه؟", reply_markup=kb([_tabs()]))


async def _list(cb: CallbackQuery, session: AsyncSession, settings: Settings, kind: str, page: int):
    title, role = KINDS.get(kind, KINDS["c"])
    cond = [User.role.is_(None) if role is None else User.role == role,
            User.telegram_id.not_in(list(settings.admin_ids))]
    total = await session.scalar(select(func.count(User.id)).where(*cond))
    rows = (await session.execute(select(User).where(*cond).order_by(User.id.desc())
                                  .offset(page * PER_PAGE).limit(PER_PAGE))).scalars().all()
    buttons = [[btn(f"{'🟢' if u.is_active else '⛔'} {u.full_name or u.telegram_id}", f"adm:ud:{u.id}:{kind}:{page}")]
               for u in rows]
    buttons += [pager(f"adm:ul:{kind}", page, total), _tabs()]
    await show(cb, f"<b>{title}</b> ({total})\n🟢 فعال  ⛔ غیرفعال", kb([b for b in buttons if b]))


@router.callback_query(F.data.startswith("adm:ul:"))
async def users_list(cb: CallbackQuery, session: AsyncSession, settings: Settings):
    await _list(cb, session, settings, cb.data.split(":")[2], arg(cb, 3))


async def _detail(cb: CallbackQuery, session: AsyncSession, user_id: int, kind: str, page: int):
    u = await session.get(User, user_id)
    if u is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    role = {Role.COACH: "مربی", Role.ATHLETE: "ورزشکار", Role.ADMIN: "ادمین", None: "فعال‌نشده"}[u.role]
    text = (f"<b>{esc(u.full_name)}</b> (@{esc(u.username or '-')})\nشناسه: <code>{u.telegram_id}</code>\n"
            f"نقش: {role}\nدسترسی: {'🟢 فعال' if u.is_active else '⛔ غیرفعال'}\nعضویت: {fmt_date(u.created_at)}")
    rows = [[btn("🔒 غیرفعال‌سازی" if u.is_active else "🔓 فعال‌سازی",
                 f"adm:ut:{u.id}:{0 if u.is_active else 1}:{kind}:{page}")]]
    if u.role == Role.COACH:
        coach_id = await session.scalar(select(Coach.id).where(Coach.user_id == u.id))
        if coach_id:
            rows.append([btn("💳 مدیریت اشتراک", f"adm:cd:{coach_id}:0")])
    elif u.role == Role.ATHLETE:
        coach = (await session.execute(
            select(Coach).join(CoachAthlete, CoachAthlete.coach_id == Coach.id)
            .join(Athlete, Athlete.id == CoachAthlete.athlete_id).where(Athlete.user_id == u.id))).scalar_one_or_none()
        if coach:
            text += f"\nمربی: {esc(coach.display_name or coach.user.full_name)}"
    rows.append([btn("⬅️ بازگشت", f"adm:ul:{kind}:{page}")])
    await show(cb, text, kb(rows))


@router.callback_query(F.data.startswith("adm:ud:"))
async def user_detail(cb: CallbackQuery, session: AsyncSession):
    await _detail(cb, session, arg(cb, 2), cb.data.split(":")[3], arg(cb, 4))


@router.callback_query(F.data.startswith("adm:ut:"))
async def user_toggle(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot, settings: Settings):
    u = await session.get(User, arg(cb, 2))
    active = arg(cb, 3) == 1   # مقدار صریح: دوبار زدن وضعیت را برنمی‌گرداند
    if u is None or u.telegram_id in settings.admin_ids:
        await cb.answer("این کاربر قابل تغییر نیست.", show_alert=True)
        return
    if u.is_active != active:
        u.is_active = active
        await record_audit(session, action="user.access_changed", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="user", target_id=u.id,
                           details={"is_active": active})
        await session.flush()
        await safe_send(bot, u.telegram_id, "✅ دسترسی شما دوباره فعال شد." if active else INACTIVE,
                        reply_markup=M.menu_for_role(u.role, active))
    await _detail(cb, session, u.id, cb.data.split(":")[4], arg(cb, 5))


def build_router() -> Router:
    return reusable(router)
