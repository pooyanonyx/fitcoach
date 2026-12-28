"""پنل ادمین: مربیان، کدها، پرداخت‌ها، اشتراک‌ها، تنظیمات، آمار، گزارش عملیات."""
from __future__ import annotations

from datetime import timedelta

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.keyboards.menus import back_keyboard, menu_for_role
from app.bot.states import AdminStates
from app.config import Settings
from app.database.models import (
    Athlete, AuditLog, Coach, CoachAthlete, CodeKind, CodeStatus, Exercise, Invoice, InvoiceStatus, Plan, Program, Role,
    Subscription, User,
)
from app.handlers.helpers import PER_PAGE, arg, bot_username, btn, kb, pager, reusable, show
from app.security.authorization import AuthContext
from app.security.audit import record_audit
from app.services import code_service, payment_service, settings_service as cfg, subscription_service as subs
from app.services.exercise_service import storage_used, total_media_bytes
from app.services.notification_service import safe_send
from app.services.payment_notify import review_caption, review_keyboard
from app.utils.dates import as_utc, fmt_date, utcnow
from app.services import credit_service
from app.utils.text import esc, money, parse_int

router = Router(name="admin_dashboard")
router.message.filter(RoleFilter(Role.ADMIN))
router.callback_query.filter(RoleFilter(Role.ADMIN))


# ---------- مربیان ----------
async def _coach_list(session: AsyncSession, page: int, only_sub_issue: bool = False):
    """Paginated coach list. Filtering and paging happen in the database."""
    end_subq = (select(func.max(Subscription.ends_at))
                .where(Subscription.coach_id == Coach.id).correlate(Coach).scalar_subquery())
    base = (select(Coach, end_subq.label("ends_at"))
            .join(User, User.id == Coach.user_id).where(User.role == Role.COACH))
    now = utcnow()
    if only_sub_issue:
        base = base.where(or_(end_subq.is_(None), end_subq <= now + timedelta(days=7)))
    total = int((await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one())
    rows = (await session.execute(base.order_by(Coach.id.desc())
                                  .offset(page * PER_PAGE).limit(PER_PAGE))).all()
    items = []
    for c, end in rows:
        end = as_utc(end) if end is not None else None
        items.append((c, end, end is not None and end > now))
    return items, total


async def _render_coaches(target, session, page=0, sub_mode=False):
    items, total = await _coach_list(session, page, sub_mode)
    if not total:
        await show(target, "موردی وجود ندارد.", kb([[btn(M.BACK, "nv:home")]]))
        return
    rows = []
    for c, end, active in items:
        icon = "🟢" if active else ("🔴" if end else "⚪️")
        flag = "" if c.user.is_active else " ⛔"
        rows.append([btn(f"{icon} {c.user.full_name or c.user.telegram_id}{flag}", f"adm:cd:{c.id}:{page}")])
    rows.append(pager("adm:cs" if sub_mode else "adm:cl", page, total))
    rows.append([btn(M.BACK, "nv:home")])
    title = "اشتراک‌های نزدیک به پایان/منقضی" if sub_mode else "مربیان"
    await show(target, f"<b>{title}</b> ({total})\n🟢 فعال  🔴 منقضی  ⚪️ بدون اشتراک", kb([r for r in rows if r]))


@router.message(F.text == M.A_COACHES)
async def coaches_menu(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _render_coaches(message, session)


@router.message(F.text == M.A_SUBS)
async def subs_menu(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _render_coaches(message, session, sub_mode=True)


@router.callback_query(F.data.startswith("adm:cl:"))
async def coaches_page(cb: CallbackQuery, session: AsyncSession):
    await _render_coaches(cb, session, arg(cb, 2))


@router.callback_query(F.data.startswith("adm:cs:"))
async def subs_page(cb: CallbackQuery, session: AsyncSession):
    await _render_coaches(cb, session, arg(cb, 2), True)


async def _coach_detail(cb: CallbackQuery, session: AsyncSession, coach_id: int, page: int):
    c = await session.get(Coach, coach_id)
    if c is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    snap = await subs.status_snapshot(session, c)
    n_ath = (await session.execute(select(func.count()).select_from(CoachAthlete).where(CoachAthlete.coach_id == c.id))).scalar_one()
    n_prog = (await session.execute(select(func.count()).select_from(Program).where(Program.coach_id == c.id))).scalar_one()
    used = await storage_used(session, c.id)
    status = subs.status_line(snap, none="—") if (snap["active"] or snap["end"]) else "—"
    u = c.user
    text = (f"<b>{esc(u.full_name)}</b> (@{esc(u.username or '-')})\nشناسه: <code>{u.telegram_id}</code>\n"
            f"وضعیت حساب: {'فعال' if u.is_active else '⛔ غیرفعال'}\nاشتراک: {status}\n"
            f"برنامه‌ها: {n_prog}\nفضای رسانه: {used / 1048576:.1f} MB")
    markup = kb([
        [btn("🔒 غیرفعال‌سازی" if u.is_active else "🔓 فعال‌سازی", f"adm:ct:{c.id}:{page}:{0 if u.is_active else 1}")],
        [btn("➕ ۳۰ روز اشتراک", f"adm:cg:{c.id}:30:{page}"), btn("➕ ۳۶۵ روز", f"adm:cg:{c.id}:365:{page}")],
        [btn("➖ ۷ روز", f"adm:sr:{c.id}:7:{page}"), btn("➖ ۳۰ روز", f"adm:sr:{c.id}:30:{page}"),
         btn("➖ تعداد دلخواه", f"adm:sc:{c.id}")],
        [btn("0️⃣ صفر کردن اشتراک", f"adm:sr:{c.id}:0:{page}")],
        [btn("➕ ۵ اعتبار برنامه", f"adm:cr:{c.id}:1:{page}"), btn("➖ ۵ اعتبار", f"adm:cr:{c.id}:0:{page}")],
        [btn("📊 جزئیات اعتبار", f"adm:ci:{c.id}")],
        [btn("⬅️ بازگشت", f"adm:cl:{page}")],
    ])
    await show(cb, text, markup)


@router.callback_query(F.data.startswith("adm:cd:"))
async def coach_detail(cb: CallbackQuery, session: AsyncSession):
    await _coach_detail(cb, session, arg(cb, 2), arg(cb, 3))


@router.callback_query(F.data.startswith("adm:ct:"))
async def coach_toggle(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    c = await session.get(Coach, arg(cb, 2))
    if c:
        parts = cb.data.split(":")   # دکمه‌های قدیمی وضعیت مقصد ندارند
        c.user.is_active = bool(int(parts[4])) if len(parts) > 4 else not c.user.is_active
        await record_audit(session, action="coach.toggled", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="coach", target_id=c.id,
                           details={"is_active": c.user.is_active})
        await session.flush()
    await _coach_detail(cb, session, arg(cb, 2), arg(cb, 3))


@router.callback_query(F.data.startswith("adm:cg:"))
async def coach_grant(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot):
    days = arg(cb, 3)
    if days not in (30, 365):
        await cb.answer("نامعتبر", show_alert=True)
        return
    c = await session.get(Coach, arg(cb, 2))
    if c:
        sub = await subs.grant_days(session, c.id, days, Plan.MANUAL)
        await record_audit(session, action="subscription.granted", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="coach", target_id=c.id,
                           details={"days": days})
        await session.commit()
        await safe_send(bot, c.user.telegram_id, f"🎁 اشتراک شما تا {fmt_date(sub.ends_at)} تمدید شد.")
    await _coach_detail(cb, session, arg(cb, 2), arg(cb, 4))


# ---------- کدهای فعال‌سازی ----------
async def _make_coach_code(session: AsyncSession, auth: AuthContext, bot: Bot) -> str:
    code = await code_service.create_code(session, kind=CodeKind.COACH_ACTIVATION, created_by_user_id=auth.user_id)
    link = f"https://t.me/{await bot_username(bot)}?start={code}"
    return (
        f"✅ کد دعوت مربی ساخته شد:\n\n<code>{code_service.display(code)}</code>\n\n"
        f"لینک مستقیم:\n{link}\n\n"
        "🎁 با مصرف این دعوت، حساب مربی فعال می‌شود و <b>۳ روز دوره‌ی آزمایشی رایگان</b> از لحظه‌ی "
        "مصرف کد شروع می‌شود. پس از پایان ۳ روز، در صورت نبود اشتراک، داده‌های آزمایشی پاک می‌شوند.\n\n"
        "⚠️ این کد فقط همین‌جا نمایش داده می‌شود (در سیستم فقط هش آن ذخیره می‌شود). تک‌مصرف است "
        "و از «کدهای فعال‌سازی» قابل ابطال است.")


@router.message(F.text == M.A_NEWCODE)
async def new_code(message: Message, session: AsyncSession, auth: AuthContext, bot: Bot, state: FSMContext):
    await state.clear()
    await message.answer(await _make_coach_code(session, auth, bot))


@router.callback_query(F.data == "adm:kn")
async def new_code_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot, state: FSMContext):
    await state.clear()
    await show(cb, await _make_coach_code(session, auth, bot), kb([[btn("🏠 منوی اصلی", "nv:home")]]))


async def _render_codes(target, session, page=0):
    rows, total = await code_service.list_codes(session, kind=CodeKind.COACH_ACTIVATION,
                                                offset=page * PER_PAGE, limit=PER_PAGE)
    if not total:
        await show(target, "هنوز کدی ساخته نشده است.", kb([[btn(M.BACK, "nv:home")]]))
        return
    lines, buttons = [], []
    label = {CodeStatus.ACTIVE: "🟢 فعال", CodeStatus.USED: "✔️ استفاده‌شده", CodeStatus.REVOKED: "🚫 باطل"}
    for r in rows:
        extra = f" — {fmt_date(r.used_at)}" if r.used_at else ""
        lines.append(f"#{r.id} …{r.hint} | {label[r.status]}{extra}")
        if r.status == CodeStatus.ACTIVE:
            buttons.append([btn(f"🚫 ابطال #{r.id}", f"adm:kr:{r.id}:{page}")])
    buttons.append(pager("adm:kl", page, total))
    buttons.append([btn(M.BACK, "nv:home")])
    await show(target, "<b>کدهای فعال‌سازی مربی</b>\n" + "\n".join(lines), kb([b for b in buttons if b]))


@router.message(F.text == M.A_CODES)
async def codes_menu(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _render_codes(message, session)


@router.callback_query(F.data.startswith("adm:kl:"))
async def codes_page(cb: CallbackQuery, session: AsyncSession):
    await _render_codes(cb, session, arg(cb, 2))


@router.callback_query(F.data.startswith("adm:kr:"))
async def code_revoke(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    ok = await code_service.revoke_code(session, arg(cb, 2), auth.user_id)
    await cb.answer("باطل شد." if ok else "این کد دیگر فعال نیست.", show_alert=not ok)
    await _render_codes(cb, session, arg(cb, 3))


# ---------- پرداخت‌ها ----------
async def _render_pending(target, session, page=0):
    stmt = select(Invoice).where(Invoice.status == InvoiceStatus.RECEIPT_SENT)
    total = (await session.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one()
    export = [btn("📤 خروجی فاکتورها (CSV)", "adm:csv")]
    home = [btn(M.BACK, "nv:home")]
    if not total:
        await show(target, "✅ رسید در انتظار بررسی وجود ندارد.", kb([export, home]))
        return
    rows = (await session.execute(stmt.order_by(Invoice.id).offset(page * PER_PAGE).limit(PER_PAGE))).scalars().all()
    buttons = [[btn(f"#{i.id} | {i.coach.user.full_name} | {money(i.amount)}", f"adm:pd:{i.id}")] for i in rows]
    buttons += [pager("adm:pl", page, total), export, home]
    await show(target, f"<b>رسیدهای در انتظار بررسی</b> ({total})", kb([b for b in buttons if b]))


@router.callback_query(F.data == "adm:csv")
async def payments_csv(cb: CallbackQuery, session: AsyncSession):
    await cb.message.answer_document(BufferedInputFile(await payment_service.export_csv(session), "invoices.csv"),
                                     caption="همه‌ی فاکتورها")
    await cb.answer()


@router.message(F.text == M.A_PAYMENTS)
async def payments_menu(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _render_pending(message, session)


@router.callback_query(F.data.startswith("adm:pl:"))
async def payments_page(cb: CallbackQuery, session: AsyncSession):
    await _render_pending(cb, session, arg(cb, 2))


@router.callback_query(F.data.startswith("adm:pd:"))
async def payment_detail(cb: CallbackQuery, session: AsyncSession, bot: Bot):
    from app.services.payment_notify import send_review
    inv = await session.get(Invoice, arg(cb, 2))
    if inv is None or inv.status != InvoiceStatus.RECEIPT_SENT:
        await cb.answer("این فاکتور در انتظار بررسی نیست.", show_alert=True)
        return
    dup = await payment_service.find_duplicate(session, inv.receipt_hash, inv.id) if inv.receipt_hash else None
    await send_review(bot, cb.message.chat.id, inv, dup)
    await cb.answer()


async def _finish_review(cb: CallbackQuery, note: str):
    try:
        await cb.message.edit_reply_markup(reply_markup=None)
    except Exception:  # noqa: BLE001
        pass
    await cb.message.answer(note)
    await cb.answer()


@router.callback_query(F.data.startswith("adm:pa:"))
async def payment_approve(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot):
    try:
        sub = await payment_service.approve(session, arg(cb, 2), auth.user_id)
    except payment_service.PaymentError as exc:
        await session.rollback()
        await cb.answer(str(exc), show_alert=True)
        try:
            await cb.message.edit_reply_markup(reply_markup=None)
        except Exception:  # noqa: BLE001
            pass
        return
    inv = await session.get(Invoice, arg(cb, 2))
    await session.commit()   # هرگز تأییدِ ثبت‌نشده را اعلام نکن، و قفل را حین ارسال نگه ندار
    if sub is not None:
        note = (f"✅ پرداخت شما تأیید شد.\nاشتراک {subs.PLAN_LABEL[inv.plan]} تا "
                f"<b>{fmt_date(sub.ends_at)}</b> فعال است.")
    else:
        note = "✅ پرداخت شما تأیید شد و بسته‌ی اعتبار به حساب شما اضافه شد."
    await safe_send(bot, inv.coach.user.telegram_id, note,
                    reply_markup=menu_for_role(Role.COACH, inv.coach.user.is_active))
    await _finish_review(cb, f"✅ فاکتور #{inv.id} تأیید و محصول فعال شد.")


@router.callback_query(F.data.startswith("adm:pr:"))
async def payment_reject_start(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    inv = await session.get(Invoice, arg(cb, 2))
    if inv is None or inv.status != InvoiceStatus.RECEIPT_SENT:
        await cb.answer("این فاکتور قبلاً بررسی شده است.", show_alert=True)
        return
    await state.set_state(AdminStates.reject_reason)
    await state.update_data(invoice_id=inv.id)
    await cb.message.answer("دلیل رد را بنویسید (برای بدون دلیل «-» بفرستید):", reply_markup=back_keyboard())
    await cb.answer()


@router.message(AdminStates.reject_reason, F.text)
async def payment_reject_finish(message: Message, session: AsyncSession, auth: AuthContext,
                                state: FSMContext, bot: Bot):
    data = await state.get_data()
    await state.clear()
    reason = None if message.text.strip() in ("-", "") else message.text.strip()[:300]
    try:
        inv = await payment_service.reject(session, data["invoice_id"], auth.user_id, reason)
    except payment_service.PaymentError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}", reply_markup=menu_for_role(Role.ADMIN))
        return
    await session.commit()
    await safe_send(bot, inv.coach.user.telegram_id,
                    f"❌ رسید فاکتور #{inv.id} رد شد." + (f"\nدلیل: {esc(reason)}" if reason else "")
                    + "\nمی‌توانید دوباره فاکتور بسازید و رسید درست را بفرستید.",
                    reply_markup=kb([[btn("🔁 فاکتور جدید همین طرح", f"sub:pkg:{inv.product_id}" if inv.credits else f"sub:buy:{inv.plan.value}")]]))
    await message.answer(f"❌ فاکتور #{inv.id} رد شد و به خریدار اطلاع داده شد.",
                         reply_markup=menu_for_role(Role.ADMIN))


# ---------- تنظیمات ----------
async def _render_settings(target, session, settings: Settings, group: str):
    lines, rows = [], []
    for d in cfg.DEFS.values():
        if d.group != group:
            continue
        v = await cfg.get_value(session, d.key)
        if d.kind == "bool":
            shown = "روشن" if v else "خاموش"
        elif d.kind == "int":
            shown = f"{v:,} {d.unit}".strip()
        else:
            shown = v or "—"
        lines.append(f"• {d.label}: <b>{esc(shown)}</b>")
        rows.append([btn(f"✏️ {d.label}", f"adm:se:{d.key}")])
    if group == "payment":
        await payment_service.ensure_default_products(session)
        products = await payment_service.list_products(session, active_only=False)
        lines.append("\n<i>قیمت همه‌ی اشتراک‌ها و بسته‌های اعتبار فقط از محصولات زیر خوانده می‌شود.</i>")
        lines.append("\n<b>📦 محصولات (مشترک بین ربات و Mini App)</b>")
        for p in products:
            kind = "اشتراک" if p.kind == "subscription" else f"{p.credits} اعتبار"
            lines.append(f"#{p.id} | {esc(p.title)} | {kind} | {money(p.price)} تومان | "
                         f"{'فعال' if p.active else 'غیرفعال'}")
            rows.append([btn(f"✏️ قیمت {p.title[:18]}", f"af:pe:{p.id}"),
                         btn(f"✏️ نام/نوع #{p.id}", f"af:pedit:{p.id}")])
        rows.append([btn("📦 مدیریت کامل محصولات", "af:p"), btn("➕ محصول جدید", "af:pn")])
    if group == "limits":
        rows.append([btn("🔔 اعلان‌ها و یادآوری‌ها", "adm:ng"), btn("📞 تماس رسمی FitCoach", "adm:cg")])
    rows.append([btn("🏠 منوی اصلی", "nv:home")])
    title = {"payment": "تنظیمات پرداخت", "notifications": "تنظیمات اعلان‌ها و یادآوری‌ها",
             "contact": "اطلاعات تماس رسمی FitCoach (صفحه‌های عمومی)"}.get(
        group, "تنظیمات ربات و محدودیت‌ها")
    await show(target, f"<b>{title}</b>\n" + "\n".join(lines), kb(rows))


@router.callback_query(F.data == "adm:pg")
async def payset_cb(cb: CallbackQuery, session: AsyncSession, settings: Settings, state: FSMContext):
    await state.clear()
    await _render_settings(cb, session, settings, "payment")


@router.callback_query(F.data == "adm:sg")
async def botset_cb(cb: CallbackQuery, session: AsyncSession, settings: Settings, state: FSMContext):
    await state.clear()
    await _render_settings(cb, session, settings, "limits")


@router.callback_query(F.data == "adm:ng")
async def notifset_cb(cb: CallbackQuery, session: AsyncSession, settings: Settings, state: FSMContext):
    await state.clear()
    await _render_settings(cb, session, settings, "notifications")


@router.callback_query(F.data == "adm:cg")
async def contactset_cb(cb: CallbackQuery, session: AsyncSession, settings: Settings, state: FSMContext):
    await state.clear()
    await _render_settings(cb, session, settings, "contact")


@router.message(F.text == M.A_PAYSET)
async def payset_menu(message: Message, session: AsyncSession, settings: Settings, state: FSMContext):
    await state.clear()
    await _render_settings(message, session, settings, "payment")


@router.message(F.text == M.A_SETTINGS)
async def botset_menu(message: Message, session: AsyncSession, settings: Settings, state: FSMContext):
    await state.clear()
    await _render_settings(message, session, settings, "limits")


@router.callback_query(F.data.startswith("adm:se:"))
async def setting_edit(cb: CallbackQuery, session: AsyncSession, settings: Settings, state: FSMContext,
                       auth: AuthContext):
    key = cb.data.split(":", 2)[2]
    d = cfg.DEFS.get(key)
    if d is None:
        await cb.answer("نامعتبر", show_alert=True)
        return
    if d.kind == "bool":
        new = not await cfg.get_value(session, key)
        await cfg.set_value(session, key, new)
        await record_audit(session, action="setting.changed", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="setting", target_id=key,
                           details={"value": new})
        await _render_settings(cb, session, settings, d.group)
        return
    await state.set_state(AdminStates.setting_value)
    await state.update_data(key=key)
    await cb.message.answer(f"مقدار جدید «{d.label}» را بفرستید.\n{d.hint}".strip(), reply_markup=back_keyboard())
    await cb.answer()


@router.message(AdminStates.setting_value, F.text)
async def setting_save(message: Message, session: AsyncSession, settings: Settings, state: FSMContext,
                       auth: AuthContext):
    d = cfg.DEFS[(await state.get_data())["key"]]
    try:
        value = cfg.parse_value(d, message.text)
    except ValueError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}\nدوباره بفرستید.", reply_markup=back_keyboard())
        return
    await state.clear()
    await cfg.set_value(session, d.key, value)
    # مقدار کارت در لاگ ثبت نمی‌شود
    await record_audit(session, action="setting.changed", actor_user_id=auth.user_id,
                       actor_telegram_id=auth.telegram_id, target_type="setting", target_id=d.key,
                       details=None if d.key.startswith("card") else {"value": value})
    await message.answer("✅ ذخیره شد.", reply_markup=menu_for_role(Role.ADMIN))
    await _render_settings(message, session, settings, d.group)


# ---------- آمار و گزارش ----------
async def _stats_text(session: AsyncSession) -> str:
    count = lambda model, *w: session.scalar(select(func.count()).select_from(model).where(*w))  # noqa: E731
    now = utcnow()
    from app.database.models import Subscription
    active = await session.scalar(select(func.count(func.distinct(Subscription.coach_id))).where(Subscription.ends_at > now))
    revenue = await session.scalar(select(func.coalesce(func.sum(Invoice.amount), 0)).where(
        Invoice.status == InvoiceStatus.APPROVED, Invoice.is_simulated.is_(False)))
    media = await total_media_bytes(session)
    coaches = await session.scalar(select(func.count(Coach.id)).join(User, User.id == Coach.user_id)
                                   .where(User.role == Role.COACH))
    by_status = dict((await session.execute(select(Invoice.status, func.count()).group_by(Invoice.status))).all())
    invoices = " · ".join(f"{payment_service.STATUS_LABEL[k]}: {v}" for k, v in by_status.items()) or "—"
    return (
        "<b>آمار سیستم</b>\n"
        f"مربیان: {coaches} (اشتراک فعال: {active})\n"
        f"برنامه‌ها: {await count(Program)}\nرسید در انتظار: {await count(Invoice, Invoice.status == InvoiceStatus.RECEIPT_SENT)}\n"
        f"درآمد تأییدشده: {money(revenue)} تومان\nفضای رسانه: {media / 1048576:.1f} MB\nفاکتورها: {invoices}")


async def _audit_text(session: AsyncSession) -> str:
    rows = (await session.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(20))).scalars().all()
    lines = [f"{fmt_date(r.created_at, True)} | {esc(r.action)} | {esc(r.target_type or '')}:{esc(r.target_id or '')}" for r in rows]
    return "<b>۲۰ رویداد اخیر</b>\n" + ("\n".join(lines) or "—")


@router.message(F.text == M.A_STATS)
async def stats(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await message.answer(await _stats_text(session))


@router.callback_query(F.data == "adm:stats")
async def stats_cb(cb: CallbackQuery, session: AsyncSession):
    await show(cb, await _stats_text(session), kb([[btn("🏠 منوی اصلی", "nv:home")]]))


@router.message(F.text == M.A_AUDIT)
async def audit(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await message.answer(await _audit_text(session))


@router.callback_query(F.data == "adm:audit")
async def audit_cb(cb: CallbackQuery, session: AsyncSession):
    await show(cb, await _audit_text(session), kb([[btn("🏠 منوی اصلی", "nv:home")]]))


# ---------- کاهش / صفر کردن اشتراک ----------
def _what(days: int) -> str:
    return "کل اشتراک باقی‌مانده صفر شود" if days == 0 else f"{days} روز از اشتراک کم شود"


@router.callback_query(F.data.startswith("adm:sr:"))
async def reduce_confirm(cb: CallbackQuery):
    coach_id, days, page = arg(cb, 2), arg(cb, 3), arg(cb, 4)
    await show(cb, f"{_what(days)}؟\nحساب کاربر فعال می‌ماند و داده‌ای حذف نمی‌شود.",
               kb([[btn("✅ بله", f"adm:sy:{coach_id}:{days}:{page}"), btn("⬅️ انصراف", f"adm:cd:{coach_id}:{page}")]]))


async def _reduce(session: AsyncSession, auth: AuthContext, bot: Bot, coach_id: int, days: int) -> str:
    c = await session.get(Coach, coach_id)
    if c is None or days < 0:
        return "پیدا نشد."
    end = await subs.reduce_time(session, c.id, days or None)
    if end is None:
        return "این مربی اشتراک فعالی ندارد."
    await record_audit(session, action="subscription.reduced", actor_user_id=auth.user_id,
                       actor_telegram_id=auth.telegram_id, target_type="coach", target_id=c.id,
                       details={"days": days or "all"})
    await session.commit()
    result = f"اشتراک تا {fmt_date(end)} است." if end > utcnow() else "اشتراک به پایان رسید."
    await safe_send(bot, c.user.telegram_id,
                    f"ℹ️ مدیر زمان اشتراک شما را تغییر داد. {result}\nتمدید از «اشتراک من» ممکن است.")
    return "✅ " + result


@router.callback_query(F.data.startswith("adm:sy:"))
async def reduce_apply(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot):
    note = await _reduce(session, auth, bot, arg(cb, 2), arg(cb, 3, -1))
    await show(cb, esc(note), kb([[btn("⬅️ بازگشت به مربی", f"adm:cd:{arg(cb, 2)}:{arg(cb, 4)}")]]))


@router.callback_query(F.data.startswith("adm:sc:"))
async def reduce_custom(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.reduce_days)
    await state.update_data(coach_id=arg(cb, 2))
    await cb.message.answer("چند روز کم شود؟ یک عدد بفرستید.", reply_markup=back_keyboard())
    await cb.answer()


@router.message(AdminStates.reduce_days, F.text)
async def reduce_custom_apply(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext, bot: Bot):
    days = parse_int(message.text, 1, 3650)
    if days is None:
        await message.answer("یک عدد بین ۱ تا ۳۶۵۰ بفرستید.", reply_markup=back_keyboard())
        return
    coach_id = (await state.get_data()).get("coach_id", 0)
    await state.clear()
    await message.answer(esc(await _reduce(session, auth, bot, coach_id, days)), reply_markup=menu_for_role(Role.ADMIN))


@router.callback_query(F.data.startswith("adm:ci:"))
async def credit_info(cb: CallbackQuery, session: AsyncSession):
    await cb.answer(await credit_service.summary(session, arg(cb, 2)), show_alert=True)


@router.callback_query(F.data.startswith("adm:cr:"))
async def credit_adjust(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    c = await session.get(Coach, arg(cb, 2))
    if c is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    have = await credit_service.balance(session, c.id)
    amount = 5 if arg(cb, 3) == 1 else -min(5, max(have, 0))   # مانده منفی نمی‌شود
    if amount:
        await credit_service.add(session, c.id, amount, "admin", actor=auth.user_id)
        await record_audit(session, action="credits.adjusted", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="coach", target_id=c.id,
                           details={"amount": amount})
    await cb.answer(await credit_service.summary(session, c.id), show_alert=True)


def build_router() -> Router:
    return reusable(router)
