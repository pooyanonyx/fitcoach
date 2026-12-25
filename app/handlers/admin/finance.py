"""امور مالی ادمین: کیف پول مربیان، تنظیم دستی با دلیل، بسته‌های اعتبار و بررسی معرفی‌ها."""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.states import AdminStates
from app.database.models import Coach, Plan, Product, Referral, Role, User
from app.handlers.helpers import PER_PAGE, arg, btn, kb, pager, reusable, show
from app.config import Settings
from app.security.audit import record_audit
from app.security.authorization import AuthContext
from app.services import credit_service, payment_service as pay, referral_service as refs, wallet_service as wallet
from app.utils.dates import fmt_date
from app.utils.text import esc, money, parse_int

router = Router(name="admin_finance")
router.message.filter(RoleFilter(Role.ADMIN))
router.callback_query.filter(RoleFilter(Role.ADMIN))

KIND_FA = {
    "purchase": "پرداخت خرید", "refund": "برگشت کیف پول", "referral_reward": "پاداش معرفی",
    "referral_reversal": "برگشت پاداش", "admin_adjust": "تنظیم ادمین",
}


def _back_home() -> list:
    return [btn("⬅️ بازگشت", "af:h"), btn(M.BACK, "nav:home")]


async def _home(target, session):
    total = await wallet.total_balances(session)
    pending_refs = (await session.execute(select(Referral).where(Referral.status == "PENDING"))).scalars().all()
    text = ("<b>💼 امور مالی</b>\n"
            f"مجموع موجودی کیف پول مربیان: <b>{money(total)}</b> تومان\n"
            f"معرفی‌های در انتظار اولین خرید: {len(pending_refs)}\n\n"
            "هر تنظیم دستی کیف پول با شناسه‌ی ادمین، مبلغ، دلیل و زمان در گزارش عملیات ثبت می‌شود.")
    rows = [[btn("👛 کیف پول مربیان", "af:w:0"), btn("🎁 معرفی‌ها", "af:r:0")],
            [btn("📦 بسته‌های اعتبار", "af:p")],
            _back_home()]
    await show(target, text, kb(rows))


@router.message(F.text == M.A_FINANCE)
async def finance_menu(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _home(message, session)


@router.callback_query(F.data == "af:h")
async def finance_home(cb: CallbackQuery, session: AsyncSession):
    await _home(cb, session)


async def _wallets(target, session, page: int):
    base = select(Coach).join(User, User.id == Coach.user_id).where(User.role == Role.COACH)
    total = int((await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one())
    chunk = (await session.execute(base.order_by(Coach.id.desc())
                                   .offset(page * PER_PAGE).limit(PER_PAGE))).scalars().all()
    balances = await wallet.balances(session, [c.id for c in chunk])
    buttons = []
    for c in chunk:
        bal = balances.get(c.id, 0)
        buttons.append([btn(f"👤 {c.user.full_name or c.user.telegram_id} — {money(bal)}", f"af:c:{c.id}:{page}")])
    buttons.append(pager("af:w", page, total))
    buttons.append(_back_home())
    await show(target, f"<b>👛 کیف پول مربیان</b> ({total})", kb([b for b in buttons if b]))


@router.callback_query(F.data.startswith("af:w:"))
async def wallets_list(cb: CallbackQuery, session: AsyncSession):
    await _wallets(cb, session, arg(cb, 2))


async def _coach_detail(target, session, coach_id: int, page: int):
    c = await session.get(Coach, coach_id)
    if c is None:
        await show(target, "مربی پیدا نشد.", kb([_back_home()]))
        return
    bal = await wallet.balance(session, c.id)
    lines = [f"<b>{esc(c.user.full_name)}</b> (@{esc(c.user.username or '-')})",
             f"👛 کیف پول: <b>{money(bal)}</b> تومان",
             await credit_service.summary(session, c.id), ""]
    for t in await wallet.history(session, c.id, 8):
        lines.append(f"{'➕' if t.amount > 0 else '➖'} {money(abs(t.amount))} | "
                     f"{esc(KIND_FA.get(t.kind, t.kind))}" + (f" · {esc(t.description[:40])}" if t.description else ""))
    rows = [
        [btn("➕ افزودن موجودی", f"af:wa:{c.id}:1:{page}"), btn("➖ کسر موجودی", f"af:wa:{c.id}:-1:{page}")],
        [btn("⬅️ بازگشت", f"af:w:{page}")],
    ]
    await show(target, "\n".join(lines)[:4000], kb(rows))


@router.callback_query(F.data.startswith("af:c:"))
async def wallet_coach(cb: CallbackQuery, session: AsyncSession):
    await _coach_detail(cb, session, arg(cb, 2), arg(cb, 3))


@router.callback_query(F.data.startswith("af:wa:"))
async def wallet_adjust_ask(cb: CallbackQuery, state: FSMContext):
    sign = 1 if arg(cb, 3) == 1 else -1
    await state.set_state(AdminStates.wallet_amount)
    await state.update_data(coach_id=arg(cb, 2), sign=sign, page=arg(cb, 4))
    await show(cb, "مبلغ را به تومان بفرستید (فقط عدد):", kb([[btn("⬅️ انصراف", "af:h")]]))


@router.message(AdminStates.wallet_amount, F.text)
async def wallet_adjust_amount(message: Message, state: FSMContext):
    amount = parse_int(message.text, 1, 10**11)
    if amount is None:
        await message.answer("یک عدد مثبت بفرستید.",
                             reply_markup=kb([[btn("⬅️ انصراف", "af:h")]]))
        return
    data = await state.get_data()
    await state.set_state(AdminStates.wallet_reason)
    await state.update_data(wallet_amount=amount * int(data.get("sign", 1)))
    await message.answer("دلیل این تنظیم دستی را بنویسید (برای گزارش عملیات):", reply_markup=M.back_keyboard())


@router.message(AdminStates.wallet_reason, F.text)
async def wallet_adjust_reason(message: Message, session: AsyncSession, auth: AuthContext,
                               state: FSMContext, bot: Bot):
    data = await state.get_data()
    await state.clear()
    reason = " ".join((message.text or "").split())[:200]
    if len(reason) < 2:
        await message.answer("دلیل را بنویسید.", reply_markup=M.menu_for_role(Role.ADMIN))
        return
    coach_id, amount = int(data.get("coach_id", 0)), int(data.get("wallet_amount", 0))
    try:
        await wallet.apply(session, coach_id, amount, "admin_adjust", description=reason,
                           actor_user_id=auth.user_id)
    except wallet.WalletError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}", reply_markup=M.menu_for_role(Role.ADMIN))
        return
    await record_audit(session, action="wallet.adjust", actor_user_id=auth.user_id,
                       actor_telegram_id=auth.telegram_id, target_type="coach", target_id=coach_id,
                       details={"amount": amount, "reason": reason})
    c = await session.get(Coach, coach_id)
    await session.commit()
    if c:
        note = f"ℹ️ موجودی کیف پول شما توسط مدیر تغییر کرد: {'+' if amount > 0 else '−'}{money(abs(amount))} تومان"
        from app.services.notification_service import safe_send
        await safe_send(bot, c.user.telegram_id, note)
    await message.answer(f"✅ اعمال شد. موجودی جدید: {money(await wallet.balance(session, coach_id))} تومان",
                         reply_markup=M.menu_for_role(Role.ADMIN))


def _product_lines(products) -> list[str]:
    lines = ["<b>📦 محصولات (مشترک بین ربات و Mini App)</b>"]
    for p in products:
        kind = "اشتراک " + ("ماهانه" if p.plan and p.plan.value == "MONTHLY" else "سالانه") if p.kind == "subscription" \
            else f"{p.credits} اعتبار"
        lines.append(f"#{p.id} | {esc(p.title)} | {kind} | {money(p.price)} تومان | "
                     f"{'🟢 فعال' if p.active else '🔴 غیرفعال'} | کد {p.code}")
    return lines


async def _products_screen(target, session: AsyncSession, settings: Settings):
    await pay.ensure_default_products(session)
    products = await pay.list_products(session, active_only=False)
    rows = []
    for p in products:
        rows.append([btn(("⛔ غیرفعال" if p.active else "✅ فعال") + f" #{p.id}", f"af:pt:{p.id}"),
                     btn(f"✏️ قیمت #{p.id}", f"af:pe:{p.id}")])
        rows.append([btn(f"✏️ نام / نوع #{p.id}", f"af:pedit:{p.id}")])
    rows.append([btn("➕ محصول جدید", "af:pn"), btn("⚙️ تنظیمات پرداخت", "adm:pg")])
    rows.append([btn("🏠 منوی اصلی", "nv:home")])
    await show(target, "\n".join(_product_lines(products)), kb(rows))


@router.callback_query(F.data == "af:p")
async def products_list(cb: CallbackQuery, session: AsyncSession, settings: Settings):
    await _products_screen(cb, session, settings)


@router.callback_query(F.data.startswith("af:pt:"))
async def product_toggle(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, settings: Settings):
    p = await session.get(Product, arg(cb, 2))
    if p:
        await pay.update_product(session, p, active=not p.active)
        await record_audit(session, action="product.toggled", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="product", target_id=p.id,
                           details={"active": p.active})
    await _products_screen(cb, session, settings)


@router.callback_query(F.data.startswith("af:pedit:"))
async def product_edit_menu(cb: CallbackQuery, session: AsyncSession):
    p = await session.get(Product, arg(cb, 2))
    if p is None:
        await cb.answer("محصول پیدا نشد.", show_alert=True)
        return
    kind = "اشتراک " + ("ماهانه" if p.plan and p.plan.value == "MONTHLY" else "سالانه") if p.kind == "subscription" \
        else f"بسته {p.credits} اعتبار"
    await show(cb, f"<b>ویرایش محصول #{p.id}</b>\n{esc(p.title)} | {kind} | {money(p.price)} تومان | "
                   f"{'فعال' if p.active else 'غیرفعال'}",
               kb([[btn("✏️ تغییر نام", f"af:ptitle:{p.id}")],
                   [btn("✏️ تغییر تعداد اعتبار", f"af:pcred:{p.id}")] if p.kind == "credits" else [],
                   [btn("✏️ تغییر قیمت", f"af:pe:{p.id}")],
                   [btn("⬅️ بازگشت", "af:p")]]))


@router.callback_query(F.data.startswith("af:ptitle:"))
async def product_title_ask(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.product_edit_title)
    await state.update_data(product_id=arg(cb, 2))
    await show(cb, "نام جدید محصول را بفرستید:", kb([[btn("❌ انصراف", "af:p")]]))


@router.message(AdminStates.product_edit_title, F.text)
async def product_title_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    pid = (await state.get_data()).get("product_id")
    await state.clear()
    p = await session.get(Product, pid)
    if p:
        try:
            await pay.update_product(session, p, title=message.text)
        except pay.PaymentError as exc:
            await message.answer(f"⚠️ {esc(str(exc))}")
            return
        await record_audit(session, action="product.updated", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="product", target_id=p.id,
                           details={"title": p.title})
    await message.answer("✅ نام محصول ذخیره شد.", reply_markup=M.menu_for_role(Role.ADMIN))


@router.callback_query(F.data.startswith("af:pcred:"))
async def product_credits_ask(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.product_edit_credits)
    await state.update_data(product_id=arg(cb, 2))
    await show(cb, "تعداد اعتبار جدید را بفرستید (۱ تا ۱۰۰۰):", kb([[btn("❌ انصراف", "af:p")]]))


@router.message(AdminStates.product_edit_credits, F.text)
async def product_credits_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    credits = parse_int(message.text, 1, 1000)
    if credits is None:
        await message.answer("عدد ۱ تا ۱۰۰۰ بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", "af:p")]]))
        return
    pid = (await state.get_data()).get("product_id")
    await state.clear()
    p = await session.get(Product, pid)
    if p:
        try:
            await pay.update_product(session, p, credits=credits)
        except pay.PaymentError as exc:
            await message.answer(f"⚠️ {esc(str(exc))}")
            return
        await record_audit(session, action="product.updated", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="product", target_id=p.id,
                           details={"credits": p.credits})
    await message.answer("✅ تعداد اعتبار ذخیره شد.", reply_markup=M.menu_for_role(Role.ADMIN))


@router.callback_query(F.data.startswith("af:pe:"))
async def product_price_ask(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.product_edit_price)
    await state.update_data(product_id=arg(cb, 2))
    await show(cb, "قیمت جدید را به تومان بفرستید:", kb([[btn("⬅️ انصراف", "af:p")]]))


@router.message(AdminStates.product_edit_price, F.text)
async def product_price_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    price = parse_int(message.text, 1, 10**11)
    if price is None:
        await message.answer("یک عدد مثبت بفرستید.",
                             reply_markup=kb([[btn("⬅️ انصراف", "af:p")]]))
        return
    pid = (await state.get_data()).get("product_id")
    await state.clear()
    p = await session.get(Product, pid)
    if p:
        await pay.update_product(session, p, price=price)
        await record_audit(session, action="product.price", actor_user_id=auth.user_id,
                           actor_telegram_id=auth.telegram_id, target_type="product", target_id=p.id,
                           details={"price": price})
    await message.answer("✅ قیمت ذخیره شد.", reply_markup=M.menu_for_role(Role.ADMIN))


@router.callback_query(F.data == "af:pn")
async def product_new_start(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await show(cb, "<b>➕ محصول جدید</b>\nنوع محصول را انتخاب کنید:", kb([
        [btn("📦 بسته‌ی اعتبار", "af:pnk:credits")],
        [btn("💳 اشتراک ماهانه", "af:pnk:MONTHLY")],
        [btn("💳 اشتراک سالانه", "af:pnk:YEARLY")],
        [btn("❌ انصراف", "af:p")],
    ]))


@router.callback_query(F.data.startswith("af:pnk:"))
async def product_new_kind(cb: CallbackQuery, state: FSMContext):
    kind = cb.data.split(":")[2]
    if kind in ("MONTHLY", "YEARLY"):
        await state.update_data(kind="subscription", plan=kind)
        prompt = "نام محصول اشتراک را بفرستید (مثلاً «اشتراک ماهانه مربی»):"
    else:
        await state.update_data(kind="credits", plan=None)
        prompt = "نام بسته‌ی جدید را بفرستید (مثلاً «بسته ۵۰ اعتبار»):"
    await state.set_state(AdminStates.product_title)
    await show(cb, prompt, kb([[btn("❌ انصراف", "af:p")]]))


@router.message(AdminStates.product_title, F.text)
async def product_new_title(message: Message, state: FSMContext):
    title = " ".join((message.text or "").split())[:120]
    if len(title) < 2:
        await message.answer("نام کوتاه است؛ دوباره بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", "af:p")]]))
        return
    await state.update_data(title=title)
    if (await state.get_data()).get("kind") == "subscription":
        await state.set_state(AdminStates.product_price)
        await message.answer("قیمت اشتراک را به تومان بفرستید:", reply_markup=M.back_keyboard())
        return
    await state.set_state(AdminStates.product_credits)
    await message.answer("تعداد اعتبار بسته را بفرستید (عدد ۱ تا ۱۰۰۰):", reply_markup=M.back_keyboard())


@router.message(AdminStates.product_credits, F.text)
async def product_new_credits(message: Message, state: FSMContext):
    credits = parse_int(message.text, 1, 1000)
    if credits is None:
        await message.answer("عدد ۱ تا ۱۰۰۰ بفرستید.", reply_markup=M.back_keyboard())
        return
    await state.set_state(AdminStates.product_price)
    await state.update_data(credits=credits)
    await message.answer("قیمت بسته را به تومان بفرستید:", reply_markup=M.back_keyboard())


@router.message(AdminStates.product_price, F.text)
async def product_new_price(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext, settings: Settings):
    price = parse_int(message.text, 1, 10**11)
    if price is None:
        await message.answer("یک عدد مثبت بفرستید.", reply_markup=M.back_keyboard())
        return
    data = await state.get_data()
    await state.clear()
    raw_kind = str(data.get("kind") or "credits")
    plan = None
    if raw_kind == "subscription" and data.get("plan") in ("MONTHLY", "YEARLY"):
        plan = Plan(data["plan"])
    try:
        p = await pay.create_product(session, title=data.get("title", ""), credits=int(data.get("credits", 0)),
                                     price=price, kind="subscription" if plan else "credits", plan=plan)
    except pay.PaymentError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}", reply_markup=M.menu_for_role(Role.ADMIN))
        return
    await session.flush()
    await record_audit(session, action="product.created", actor_user_id=auth.user_id,
                       actor_telegram_id=auth.telegram_id, target_type="product", target_id=p.id,
                       details={"title": p.title, "credits": p.credits, "price": p.price, "kind": p.kind})
    await message.answer("✅ محصول جدید ساخته شد و در ربات و Mini App قابل مشاهده است.",
                         reply_markup=M.menu_for_role(Role.ADMIN))


async def _refs_screen(target, session, page: int = 0):
    total = int((await session.execute(select(func.count()).select_from(Referral))).scalar_one())
    rows = (await session.execute(select(Referral).order_by(Referral.id.desc())
                                  .offset(page * PER_PAGE).limit(PER_PAGE))).scalars().all()
    coach_ids = {r.referrer_coach_id for r in rows}
    user_ids = {r.referred_user_id for r in rows}
    coaches = ({c.id: c for c in (await session.execute(
        select(Coach).where(Coach.id.in_(coach_ids)))).scalars()} if coach_ids else {})
    users = ({u.id: u for u in (await session.execute(
        select(User).where(User.id.in_(user_ids)))).scalars()} if user_ids else {})
    lines = ["<b>🎁 معرفی‌ها</b>"]
    buttons = []
    for r in rows:
        ref_coach = coaches.get(r.referrer_coach_id)
        user = users.get(r.referred_user_id)
        status = {"PENDING": "⏳ در انتظار", "REWARDED": "✅ پاداش داده شد", "REVERSED": "↩️ برگشت"}.get(r.status, r.status)
        lines.append(f"#{r.id} | {esc(ref_coach.user.full_name if ref_coach else '-')} ← "
                     f"{esc(user.full_name if user else '-')} | {status} | {money(r.reward_amount)}")
        if r.status == "REWARDED" and r.first_invoice_id:
            buttons.append([btn(f"↩️ برگشت پاداش #{r.id}", f"af:rr:{r.id}:{r.first_invoice_id}:{page}")])
    buttons.append(pager("af:r", page, total))
    buttons.append([btn("⬅️ بازگشت", "af:h")])
    await show(target, "\n".join(lines)[:4000], kb([b for b in buttons if b]))


@router.callback_query(F.data.startswith("af:r:"))
async def refs_list(cb: CallbackQuery, session: AsyncSession):
    await _refs_screen(cb, session, arg(cb, 2))


@router.callback_query(F.data.startswith("af:rr:"))
async def refs_reverse_ask(cb: CallbackQuery):
    ref_id, inv_id, page = arg(cb, 2), arg(cb, 3), arg(cb, 4)
    await show(cb, "پاداش این معرفی برگشت داده شود؟ پاداش هر دو طرف تا سقف موجودی کیف پولشان کسر می‌شود.",
               kb([[btn("✅ بله، برگشت", f"af:ry:{ref_id}:{inv_id}:{page}"), btn("انصراف", f"af:r:{page}")]]))


@router.callback_query(F.data.startswith("af:ry:"))
async def refs_reverse_do(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    inv_id, page = arg(cb, 3), arg(cb, 4)
    await refs.reverse_for_invoice(session, inv_id, auth.user_id)
    await record_audit(session, action="referral.reversed", actor_user_id=auth.user_id,
                       actor_telegram_id=auth.telegram_id, target_type="invoice", target_id=inv_id)
    await _refs_screen(cb, session, page)


def build_router() -> Router:
    return reusable(router)
