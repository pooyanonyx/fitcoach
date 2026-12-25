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
from app.bot.states import AdminStates
from app.config import Settings
from app.database.models import Athlete, Coach, CoachAthlete, Role, User
from app.handlers.helpers import PER_PAGE, arg, btn, kb, pager, reusable, show
from app.security.audit import record_audit
from app.security.authorization import INACTIVE, AuthContext
from app.services import admin_user_service as aus, user_service
from app.services.notification_service import safe_send
from app.utils.dates import fmt_date
from app.utils.text import esc, money, parse_int

router = Router(name="admin_users")
router.message.filter(RoleFilter(Role.ADMIN))
router.callback_query.filter(RoleFilter(Role.ADMIN))

KINDS = {"c": ("مربیان", Role.COACH), "a": ("ورزشکاران", Role.ATHLETE), "n": ("فعال‌نشده", None)}


def _tabs():
    return [btn(title, f"adm:ul:{key}:0") for key, (title, _) in KINDS.items() if key != "a"]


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
    buttons += [pager(f"adm:ul:{kind}", page, total), _tabs(), [btn(M.BACK, "nv:home")]]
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


# ---------- جستجو و مدیریت کاربر با کد شخصی ----------
@router.callback_query(F.data == "adm:us")
async def user_search_ask(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.user_search)
    await show(cb, "🔍 <b>جستجوی کاربر با کد شخصی</b>\nکد دائمی کاربر (یا کد معرف مربی) را بفرستید:",
               kb([[btn("❌ انصراف", "nv:c:users")]]))


@router.message(AdminStates.user_search, F.text)
async def user_search_do(message: Message, session: AsyncSession, state: FSMContext, settings: Settings):
    u = await user_service.find_user_by_code(session, message.text)
    if u is None:
        await message.answer("⚠️ کاربری با این کد پیدا نشد. دوباره بفرستید یا «🏠 منوی اصلی» را بزنید.",
                             reply_markup=kb([[btn("❌ انصراف", "nv:c:users"), btn("🏠 منوی اصلی", "nv:home")]]))
        return
    await state.clear()
    if u.telegram_id in settings.admin_ids:
        await message.answer("این حساب متعلق به مدیر است.",
                             reply_markup=kb([[btn("🔍 جستجوی کاربر دیگر", "adm:us"), btn("🏠 منوی اصلی", "nv:home")]]))
        return
    await _user_card(message, session, u)


async def _user_card(target, session: AsyncSession, u: User, notice: str = ""):
    o = await aus.overview(session, u)
    if o["demo_active"]:
        demo = f"فعال تا {o['demo_expires_at']} ({o['demo_days_left']} روز مانده)"
    elif o.get("demo_converted"):
        demo = "تبدیل‌شده به حساب دائمی"
    elif o.get("demo_cleaned"):
        demo = "تمام‌شده؛ داده‌های آزمایشی پاک شده"
    elif o.get("demo_expired"):
        demo = "تمام‌شده"
    else:
        demo = "ندارد"
    sub = (f"{o['subscription_plan'] or '—'} · فعال تا {o['subscription']} ({o['subscription_days_left']} روز مانده)"
           if o["subscription_active"] else (f"منقضی از {o['subscription']}" if o["subscription"] else "ندارد"))
    lines = [
        f"<b>{esc(o['name'] or '-')}</b> (@{esc(o['username'] or '-')})",
        f"شناسه تلگرام: <code>{o['telegram_id']}</code>",
        f"🪪 کد شخصی دائمی: <code>{o['personal_code']}</code>",
        f"نقش: {o['role_label']} | وضعیت: {'🟢 فعال' if o['active'] else '⛔ غیرفعال/مسدود'}",
        f"اشتراک: {sub}",
        f"🎁 دوره آزمایشی: {demo}",
        f"🎯 اعتبار ساخت برنامه: {o['credits']['remaining']}",
        f"👛 کیف پول: {money(o['wallet'])} تومان",
        f"عضویت: {o['created']}",
    ]
    uid = u.id
    rows = [
        [btn("➕ ۳۰ روز", f"au:ask:days:30:MANUAL:{uid}"), btn("➕ ۳۶۵ روز", f"au:ask:days:365:MANUAL:{uid}"),
         btn("➕ روز دلخواه", f"au:in:days:{uid}")],
        [btn("➖ ۷ روز", f"au:ask:reduce_days:7::{uid}"), btn("➖ ۳۰ روز", f"au:ask:reduce_days:30::{uid}"),
         btn("➖ روز دلخواه", f"au:in:reduce:{uid}")],
        [btn("صفر کردن اشتراک", f"au:ask:reduce_days:0::{uid}")],
        [btn("نوع: ماهانه", f"au:ask:plan:0:MONTHLY:{uid}"), btn("نوع: سالانه", f"au:ask:plan:0:YEARLY:{uid}")],
        [btn("➕ ۵ اعتبار", f"au:ask:credits:5::{uid}"), btn("➖ ۵ اعتبار", f"au:ask:credits:-5::{uid}"),
         btn("اعتبار دلخواه", f"au:in:credits:{uid}")],
        [btn("➕ افزایش کیف پول", f"au:in:wallet:1:{uid}"), btn("➖ کاهش کیف پول", f"au:in:wallet:-1:{uid}")],
        [btn("غیرفعال‌سازی حساب" if u.is_active else "فعال‌سازی حساب",
             f"au:ask:active:{0 if u.is_active else 1}::{uid}"),
         btn("مسدود کردن" if u.is_active else "رفع مسدودی",
             f"au:ask:block:{1 if u.is_active else 0}::{uid}")],
        [btn("📜 تاریخچه مالی و اشتراک", f"au:h:{uid}")],
        [btn("🔍 جستجوی کاربر دیگر", "adm:us"), btn("🏠 منوی اصلی", "nv:home")],
    ]
    await show(target, ((esc(notice) + "\n\n") if notice else "") + "\n".join(lines), kb(rows))


@router.callback_query(F.data.startswith("au:ask:"))
async def user_action_ask(cb: CallbackQuery, session: AsyncSession, settings: Settings):
    parts = cb.data.split(":")
    kind, value, plan, uid = parts[2], parts[3], parts[4], int(parts[5])
    u = await session.get(User, uid)
    if u is None or u.telegram_id in settings.admin_ids:
        await cb.answer("این کاربر قابل تغییر نیست.", show_alert=True)
        return
    labels = {"days": f"{value} روز به اشتراک اضافه شود", "reduce_days": "روزهای اشتراک کم شود" if value != "0" else "کل اشتراک فعال صفر شود",
              "plan": f"نوع اشتراک به {plan} تغییر کند", "credits": f"{value} اعتبار اعمال شود",
              "active": "دسترسی حساب فعال شود" if value == "1" else "دسترسی حساب غیرفعال شود",
              "block": "حساب مسدود شود" if value == "1" else "مسدودی حساب برداشته شود"}
    await show(cb, f"<b>تأیید عملیات</b>\n{esc(labels.get(kind, kind))} برای «{esc(u.full_name or str(u.telegram_id))}»؟\n"
                   "این تغییر در گزارش عملیات ثبت می‌شود و داده‌ای حذف نمی‌شود.",
               kb([[btn("✅ بله، انجام شود", f"au:go:{kind}:{value}:{plan}:{uid}")],
                   [btn("⬅️ انصراف", f"au:u:{uid}")]]))


@router.callback_query(F.data.startswith("au:go:"))
async def user_action_go(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, settings: Settings, bot: Bot):
    parts = cb.data.split(":")
    kind, value, plan, uid = parts[2], parts[3], parts[4], int(parts[5])
    u = await session.get(User, uid)
    if u is None or u.telegram_id in settings.admin_ids:
        await cb.answer("این کاربر قابل تغییر نیست.", show_alert=True)
        return
    body = {"type": kind, "value": int(value or 0), "plan": plan}
    try:
        await aus.apply_action(session, u, body, actor_user_id=auth.user_id, actor_telegram_id=auth.telegram_id)
    except aus.AdminUserError as exc:
        await session.rollback()   # مثلاً ردیف مربیِ نیمه‌ساخته ذخیره نشود
        await cb.answer(str(exc), show_alert=True)
        return
    await session.flush()
    if kind in ("active", "block"):
        await safe_send(bot, u.telegram_id,
                        "✅ دسترسی شما فعال شد." if u.is_active else INACTIVE,
                        reply_markup=M.menu_for_role(u.role, u.is_active))
    await cb.answer("انجام شد.")
    await _user_card(cb, session, u, "✅ عملیات انجام و ثبت شد.")


@router.callback_query(F.data.startswith("au:in:"))
async def user_input_ask(cb: CallbackQuery, state: FSMContext):
    parts = cb.data.split(":")
    what, uid = parts[2], int(parts[3])
    sign = int(parts[4]) if len(parts) > 4 else 1
    if what in ("days", "reduce"):
        await state.set_state(AdminStates.user_days)
        await state.update_data(uid=uid, mode=what)
        prompt = "تعداد روز را بفرستید (۱ تا ۳۶۵۰):"
    elif what == "credits":
        await state.set_state(AdminStates.user_credits)
        await state.update_data(uid=uid)
        prompt = "تعداد اعتبار را بفرستید (مثبت برای افزایش، منفی برای کاهش):"
    else:
        await state.set_state(AdminStates.user_wallet_amount)
        await state.update_data(uid=uid, sign=sign)
        prompt = "مبلغ را به تومان بفرستید (فقط عدد مثبت):"
    await show(cb, prompt, kb([[btn("❌ انصراف", f"au:u:{uid}")]]))


@router.message(AdminStates.user_days, F.text)
async def user_days_input(message: Message, session: AsyncSession, state: FSMContext):
    days = parse_int(message.text, 1, 3650)
    if days is None:
        uid = int((await state.get_data()).get("uid", 0))
        await message.answer("یک عدد بین ۱ تا ۳۶۵۰ بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", f"au:u:{uid}")]]))
        return
    data = await state.get_data()
    await state.clear()
    uid = int(data.get("uid", 0))
    u = await session.get(User, uid)
    if u is None:
        return
    if data.get("mode") == "reduce":
        callback = f"au:go:reduce_days:{days}::{uid}"
        label = f"{days} روز از اشتراک کم شود"
    else:
        callback = f"au:go:days:{days}:MANUAL:{uid}"
        label = f"{days} روز به اشتراک اضافه شود"
    await message.answer(f"<b>تأیید عملیات</b>\n{label} برای «{esc(u.full_name or str(u.telegram_id))}»؟",
                         reply_markup=kb([[btn("✅ بله، انجام شود", callback)],
                                          [btn("⬅️ انصراف", f"au:u:{uid}")]]))


@router.message(AdminStates.user_credits, F.text)
async def user_credits_input(message: Message, session: AsyncSession, state: FSMContext):
    amount = parse_int(message.text.replace("+", ""), -1000, 1000)
    if amount is None or amount == 0:
        uid = int((await state.get_data()).get("uid", 0))
        await message.answer("یک عدد غیرصفر بین ۱۰۰۰- و ۱۰۰۰ بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", f"au:u:{uid}")]]))
        return
    data = await state.get_data()
    await state.clear()
    uid = int(data.get("uid", 0))
    u = await session.get(User, uid)
    if u is None:
        return
    await message.answer(f"<b>تأیید عملیات</b>\n{amount} اعتبار برای «{esc(u.full_name or str(u.telegram_id))}» اعمال شود؟",
                         reply_markup=kb([[btn("✅ بله، انجام شود", f"au:go:credits:{amount}::{uid}")],
                                          [btn("⬅️ انصراف", f"au:u:{uid}")]]))


@router.message(AdminStates.user_wallet_amount, F.text)
async def user_wallet_amount(message: Message, state: FSMContext):
    amount = parse_int(message.text, 1, 10**11)
    if amount is None:
        uid = int((await state.get_data()).get("uid", 0))
        await message.answer("یک عدد مثبت بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", f"au:u:{uid}")]]))
        return
    data = await state.get_data()
    await state.set_state(AdminStates.user_wallet_reason)
    await state.update_data(wallet_amount=amount * int(data.get("sign", 1)))
    await message.answer("دلیل این تنظیم مالی را بنویسید (الزامی؛ در گزارش عملیات ثبت می‌شود):",
                         reply_markup=kb([[btn("❌ انصراف", f"au:u:{int(data.get('uid', 0))}")]]))


@router.message(AdminStates.user_wallet_reason, F.text)
async def user_wallet_reason(message: Message, session: AsyncSession, state: FSMContext):
    reason = " ".join((message.text or "").split())[:200]
    if len(reason) < 2:
        uid = int((await state.get_data()).get("uid", 0))
        await message.answer("دلیل را بنویسید.",
                             reply_markup=kb([[btn("❌ انصراف", f"au:u:{uid}")]]))
        return
    data = await state.get_data()
    await state.update_data(wallet_reason=reason)
    uid = int(data.get("uid", 0))
    u = await session.get(User, uid)
    if u is None:
        await state.clear()
        return
    amount = int(data.get("wallet_amount", 0))
    await message.answer(f"<b>تأیید عملیات</b>\n{'افزودن' if amount > 0 else 'کسر'} {money(abs(amount))} تومان "
                         f"برای «{esc(u.full_name or str(u.telegram_id))}»\nدلیل: {esc(reason)}",
                         reply_markup=kb([[btn("✅ بله، انجام شود", "au:gw")],
                                          [btn("⬅️ انصراف", f"au:u:{uid}")]]))


@router.callback_query(F.data == "au:gw")
async def user_wallet_confirm(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext, bot: Bot):
    data = await state.get_data()
    await state.clear()
    uid, amount, reason = int(data.get("uid", 0)), int(data.get("wallet_amount", 0)), str(data.get("wallet_reason") or "")
    u = await session.get(User, uid)
    if u is None:
        await cb.answer("کاربر پیدا نشد.", show_alert=True)
        return
    try:
        await aus.apply_action(session, u, {"type": "wallet", "value": amount, "reason": reason},
                               actor_user_id=auth.user_id, actor_telegram_id=auth.telegram_id)
    except aus.AdminUserError as exc:
        await session.rollback()   # مثلاً ردیف مربیِ نیمه‌ساخته ذخیره نشود
        await cb.answer(str(exc), show_alert=True)
        return
    await session.flush()
    await cb.answer("انجام شد.")
    await safe_send(bot, u.telegram_id,
                    f"ℹ️ موجودی کیف پول شما توسط مدیر تغییر کرد: {'+' if amount > 0 else '−'}{money(abs(amount))} تومان")
    await _user_card(cb, session, u, "✅ تنظیم کیف پول انجام و ثبت شد.")


@router.callback_query(F.data.startswith("au:u:"))
async def user_card_back(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    u = await session.get(User, arg(cb, 2))
    if u is not None:
        await _user_card(cb, session, u)


@router.callback_query(F.data.startswith("au:h:"))
async def user_history(cb: CallbackQuery, session: AsyncSession):
    u = await session.get(User, arg(cb, 2))
    if u is None:
        await cb.answer("کاربر پیدا نشد.", show_alert=True)
        return
    o = await aus.overview(session, u)
    lines = [f"<b>📜 تاریخچه «{esc(o['name'] or o['personal_code'])}»</b>", "", "<b>اشتراک‌ها</b>"]
    lines += [f"#{s['id']} | {s['plan']} | {s['starts']} → {s['ends']}" for s in o["subscriptions"]] or ["—"]
    lines += ["", "<b>فاکتورها</b>"]
    lines += [f"#{i['id']} | {i['plan']} | {money(i['amount'])} | {i['status']} | {i['created']}" for i in o["invoices"]] or ["—"]
    lines += ["", "<b>تراکنش‌های کیف پول</b>"]
    lines += [f"{'+' if t['amount'] > 0 else '−'}{money(abs(t['amount']))} | {t['kind']} | {t['description']} | {t['created']}"
              for t in o["wallet_transactions"]] or ["—"]
    lines += ["", "<b>تغییرات اعتبار</b>"]
    lines += [f"{e['amount']:+d} | {e['source']} | {e['created']}" for e in o["credit_history"]] or ["—"]
    await show(cb, "\n".join(lines)[:4000], kb([[btn("⬅️ بازگشت به کاربر", f"au:u:{u.id}")]]))


def build_router() -> Router:
    return reusable(router)
