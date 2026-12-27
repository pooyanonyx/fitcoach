"""پشتیبانی: کاربر (فعال‌نشده، مربی، ورزشکار) پیام می‌دهد؛ ادمین پاسخ می‌دهد و می‌بندد.

دسترسی‌ها در هر هندلر با فیلتر نقش بررسی می‌شود؛ کاربر عادی هیچ‌وقت تیکت دیگری را نمی‌بیند
(تیکتِ کاربر همیشه از شناسه‌ی خودش پیدا می‌شود، نه از داده‌ی دکمه).
"""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import BaseFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.states import AdminStates, UserStates
from app.config import Settings
from app.database.models import Invoice, Role, Ticket, User
from app.handlers.helpers import arg, btn, kb, reusable
from app.security.authorization import AuthContext
from app.services import ticket_service as tickets
from app.services.notification_service import safe_send
from app.utils.text import esc

router = Router(name="support")


class MemberOrVisitor(BaseFilter):
    async def __call__(self, event, role: Role | None = None, auth: AuthContext | None = None) -> bool:
        return auth is not None and auth.is_active and role != Role.ADMIN


USER = MemberOrVisitor()
ADMIN = RoleFilter(Role.ADMIN)


def _log(messages) -> str:
    return "\n\n".join(f"<b>{'پشتیبانی' if m.from_admin else 'کاربر'}:</b> {esc(m.text[:300])}"
                       f"{' 🖼' if m.photo_file_id else ''}" for m in messages)[-3000:]


def _admin_buttons(ticket_id: int):
    return kb([[btn("✍️ پاسخ", f"tk:a:{ticket_id}"), btn("✅ بستن", f"tk:c:{ticket_id}")],
               [btn("📄 گفتگو", f"tk:v:{ticket_id}")]])


async def _send(bot: Bot, chat_id: int, text: str, photo: str | None, markup) -> bool:
    if not photo:
        return await safe_send(bot, chat_id, text, reply_markup=markup)
    try:
        await bot.send_photo(chat_id, photo, caption=text[:1000], reply_markup=markup)
        return True
    except TelegramAPIError:
        return False


# ---------- کاربر ----------
async def _ask(target: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    ticket = await tickets.open_ticket(session, auth.user_id)
    text = "🎫 پیام خود را برای ادمین بنویسید (متن یا عکس):"
    if ticket:
        text = (f"🎫 <b>تیکت #{ticket.id} باز است</b>\n\n{_log(await tickets.history(session, ticket.id, 5))}"
                "\n\nپیام بعدی‌تان به همین تیکت اضافه می‌شود:")
    await state.set_state(UserStates.ticket)
    await target.answer(text, reply_markup=M.back_keyboard())


@router.message(USER, F.text == M.SUPPORT)
async def support_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _ask(message, session, auth, state)


@router.callback_query(USER, F.data == "tk:r")
async def support_reply(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await _ask(cb.message, session, auth, state)
    await cb.answer()


@router.message(USER, UserStates.ticket, F.text | F.photo)
async def support_send(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                       bot: Bot, settings: Settings, role: Role | None, current_user: User):
    body = (message.text or message.caption or "")[:tickets.MAX_TEXT]
    photo = message.photo[-1].file_id if message.photo else None
    ticket = await tickets.get_or_open(session, auth.user_id)
    await tickets.add_message(session, ticket, auth.user_id, body, photo_file_id=photo)
    await session.commit()
    await state.clear()
    await message.answer(f"✅ پیام شما در تیکت #{ticket.id} ثبت شد. پاسخ همین‌جا می‌رسد.",
                         reply_markup=M.menu_for_role(role))
    who = {Role.COACH: "مربی", Role.ATHLETE: "ورزشکار", None: "کاربر فعال‌نشده"}[role]
    note = (f"🎫 <b>تیکت #{ticket.id}</b> — {who}\n{esc(current_user.full_name)} "
            f"(@{esc(current_user.username or '-')})\nشناسه: <code>{auth.telegram_id}</code>\n\n{esc(body[:700])}")
    for admin_id in settings.admin_ids:
        await _send(bot, admin_id, note, photo, _admin_buttons(ticket.id))


@router.message(USER, UserStates.ticket)
async def support_other(message: Message):
    await message.answer("فقط متن یا عکس بفرستید.", reply_markup=M.back_keyboard())


# ---------- ادمین ----------
@router.message(ADMIN, F.text == M.A_TICKETS)
async def ticket_list(message: Message, session: AsyncSession, state: FSMContext):
    await state.clear()
    rows = await tickets.open_list(session)
    buttons = []
    for t in rows[:30]:
        user = await session.get(User, t.user_id)
        buttons.append([btn(f"#{t.id} | {user.full_name or user.telegram_id}", f"tk:v:{t.id}")])
    buttons.append([btn("🏠 منوی اصلی", "nv:home")])
    await message.answer(f"<b>تیکت‌های باز</b> ({len(rows)})" if rows else "✅ تیکت بازی وجود ندارد.",
                         reply_markup=kb(buttons))


@router.callback_query(ADMIN, F.data == "tk:list")
async def ticket_list_cb(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    rows = await tickets.open_list(session)
    buttons = []
    for t in rows[:30]:
        user = await session.get(User, t.user_id)
        buttons.append([btn(f"#{t.id} | {user.full_name or user.telegram_id}", f"tk:v:{t.id}")])
    from app.handlers.helpers import show
    await show(cb, f"<b>تیکت‌های باز</b> ({len(rows)})" if rows else "✅ تیکت بازی وجود ندارد.",
               kb(buttons + [[btn("🏠 منوی اصلی", "nv:home")]]))


@router.callback_query(ADMIN, F.data.startswith("tk:v:"))
async def ticket_view(cb: CallbackQuery, session: AsyncSession, bot: Bot):
    ticket = await session.get(Ticket, arg(cb, 2))
    if ticket is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    messages = await tickets.history(session, ticket.id)
    await cb.message.answer(f"<b>تیکت #{ticket.id}</b>\n\n{_log(messages)}",
                            reply_markup=_admin_buttons(ticket.id) if ticket.status == "OPEN" else None)
    for m in [m for m in messages if m.photo_file_id][-3:]:
        await _send(bot, cb.message.chat.id, f"عکس تیکت #{ticket.id}", m.photo_file_id, None)
    await cb.answer()


async def _ask_reply(cb: CallbackQuery, state: FSMContext, ticket: Ticket):
    await state.set_state(AdminStates.ticket_reply)
    await state.update_data(ticket_id=ticket.id)
    await cb.message.answer(f"پاسخ تیکت #{ticket.id} را بنویسید:", reply_markup=M.back_keyboard())
    await cb.answer()


@router.callback_query(ADMIN, F.data.startswith("tk:a:"))
async def reply_start(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    ticket = await session.get(Ticket, arg(cb, 2))
    if ticket is None or ticket.status != "OPEN":
        await cb.answer("این تیکت بسته شده است.", show_alert=True)
        return
    await _ask_reply(cb, state, ticket)


@router.callback_query(ADMIN, F.data.startswith("adm:pm:"))
async def message_buyer(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    """پیام به خریدارِ یک فاکتور؛ پاسخ او در همان تیکت برمی‌گردد."""
    inv = await session.get(Invoice, arg(cb, 2))
    if inv is None:
        await cb.answer("فاکتور پیدا نشد.", show_alert=True)
        return
    await _ask_reply(cb, state, await tickets.get_or_open(session, inv.coach.user_id))


@router.message(ADMIN, AdminStates.ticket_reply, F.text)
async def reply_send(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext, bot: Bot):
    ticket = await session.get(Ticket, (await state.get_data()).get("ticket_id", 0))
    await state.clear()
    menu = M.menu_for_role(Role.ADMIN)
    if ticket is None or ticket.status != "OPEN":
        await message.answer("این تیکت بسته شده است.", reply_markup=menu)
        return
    await tickets.add_message(session, ticket, auth.user_id, message.text, from_admin=True)
    user = await session.get(User, ticket.user_id)
    ok = await safe_send(bot, user.telegram_id, f"📩 <b>پاسخ پشتیبانی</b> (تیکت #{ticket.id})\n\n{esc(message.text[:2000])}",
                         reply_markup=kb([[btn("✍️ پاسخ", "tk:r")]]))
    await message.answer("✅ ارسال شد." if ok else "⚠️ ارسال نشد؛ شاید کاربر ربات را مسدود کرده است.",
                         reply_markup=menu)


@router.callback_query(ADMIN, F.data.startswith("tk:c:"))
async def ticket_close(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot):
    ticket = await session.get(Ticket, arg(cb, 2))
    if ticket is None or not await tickets.close(session, ticket, auth.user_id):
        await cb.answer("این تیکت قبلاً بسته شده است.", show_alert=True)
        return
    user = await session.get(User, ticket.user_id)
    await safe_send(bot, user.telegram_id, f"✅ تیکت #{ticket.id} بسته شد.")
    await cb.message.answer(f"تیکت #{ticket.id} بسته شد.")
    await cb.answer()


def build_router() -> Router:
    return reusable(router)
