"""پیام‌رسانی ادمین در ربات: ارسال همگانی و پیام خصوصی با کد شخصی.

هر پیام می‌تواند متن، تصویر، یا تصویر با کپشن اختیاری باشد. تصویر انتخاب‌شده فقط
در حافظه‌ی موقت نگه داشته می‌شود تا پس از تأیید ادمین مستقیم به تلگرام فرستاده شود.
"""
from __future__ import annotations

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.states import AdminStates
from app.database.models import Role, User
from app.handlers.helpers import btn, kb, reusable, show
from app.security.authorization import AuthContext
from app.services import admin_message_service as msgs, user_service
from app.utils.text import esc

router = Router(name="admin_messages")
router.message.filter(RoleFilter(Role.ADMIN))
router.callback_query.filter(RoleFilter(Role.ADMIN))

COMPOSE_HINT = ("متن پیام را بنویسید، یا عکس (JPG/PNG/WebP) را با کپشن اختیاری بفرستید.\n"
                "برای تصویر بدون متن، عکس را بدون کپشن بفرستید.")


def _home_row():
    return [btn("📨 پیام‌ها", "adm:msg"), btn("🏠 منوی اصلی", "nv:home")]


def _recipient_text(u: User) -> str:
    r = msgs.recipient_view(u)
    status = "🟢 فعال" if r["active"] else "⛔ غیرفعال"
    return (f"<b>{esc(r['name'] or '—')}</b>"
            + (f" (@{esc(r['username'])})" if r["username"] else "")
            + f"\n🪪 کد شخصی: <code>{esc(r['personal_code'])}</code>"
            + f"\nنقش: {r['role_label']} · وضعیت: {status}")


async def _read_image(message: Message, bot: Bot) -> tuple[bytes, str]:
    """تصویر دریافتی از ادمین را در حافظه می‌خواند؛ هیچ فایلی روی سرور ذخیره نمی‌شود."""
    src = None
    if message.photo:
        src = message.photo[-1]
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        src = message.document
    if src is None:
        raise msgs.MessageError("فقط عکس یا فایل تصویری (JPG، PNG، WebP) بفرستید.")
    if getattr(src, "file_size", None) and src.file_size > msgs.MAX_IMAGE:
        raise msgs.MessageError("حجم تصویر حداکثر ۸ مگابایت است.")
    buf = await bot.download(src)
    data = buf.getvalue() if hasattr(buf, "getvalue") else bytes(buf)
    img, ext, _ = msgs.prepare_image(data)
    return img, f"image.{ext}"


async def _render_menu(target, session: AsyncSession) -> None:
    total = await msgs.count_users(session)
    text = (f"<b>📨 پیام‌ها به کاربران</b>\n"
            f"👥 کاربران ثبت‌شده‌ی ربات: <b>{total}</b>\n\n"
            "پیام همگانی برای همه‌ی کاربران ربات ارسال می‌شود. پیام خصوصی با کد شخصی دائمی کاربر فرستاده می‌شود.\n"
            "پیام می‌تواند متن، تصویر، یا تصویر با کپشن باشد.")
    await show(target, text, kb([
        [btn("📢 پیام همگانی", "adm:msg:b")],
        [btn("✉️ پیام خصوصی", "adm:msg:p")],
        [btn("🏠 منوی اصلی", "nv:home")],
    ]))


@router.callback_query(F.data == "adm:msg")
async def messages_menu(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _render_menu(cb, session)


@router.callback_query(F.data == "adm:msg:c")
async def messages_cancel(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    await state.clear()
    await _render_menu(cb, session)
    await cb.answer("لغو شد.")


# ---------- پیام همگانی ----------
@router.callback_query(F.data == "adm:msg:b")
async def broadcast_start(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    total = await msgs.count_users(session)
    if not total:
        await cb.answer("هنوز کاربری در ربات ثبت نشده است.", show_alert=True)
        return
    await state.set_state(AdminStates.broadcast_text)
    await state.update_data(request_id=msgs.new_request_id())
    await show(cb, f"<b>📢 پیام همگانی</b>\nاین پیام برای همه‌ی <b>{total}</b> کاربر ربات ارسال می‌شود.\n\n"
                   + COMPOSE_HINT, kb([[btn("❌ انصراف", "adm:msg:c")]]))


@router.message(AdminStates.broadcast_text, F.text)
async def broadcast_confirm(message: Message, session: AsyncSession, state: FSMContext):
    try:
        text = msgs.clean_text(message.text)
    except msgs.MessageError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}\nدوباره بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", "adm:msg:c")]]))
        return
    data = await state.get_data()
    request_id = data.get("request_id") or msgs.new_request_id()
    await state.update_data(text=text, image=None, filename=None, request_id=request_id)
    total = await msgs.count_users(session)
    preview = text if len(text) <= 600 else text[:600] + "…"
    await message.answer(
        f"<b>تأیید ارسال همگانی</b>\nگیرندگان: <b>{total}</b> کاربر\n\n{esc(preview)}\n\nارسال شود؟",
        reply_markup=kb([[btn(f"✅ ادامه و ارسال به {total} کاربر", "adm:msg:go")],
                         [btn("❌ انصراف", "adm:msg:c")]]))


@router.message(AdminStates.broadcast_text, F.photo | F.document)
async def broadcast_photo(message: Message, session: AsyncSession, state: FSMContext, bot: Bot):
    try:
        image, filename = await _read_image(message, bot)
        caption = msgs.clean_caption(message.caption)
    except msgs.MessageError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}\nدوباره بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", "adm:msg:c")]]))
        return
    data = await state.get_data()
    request_id = data.get("request_id") or msgs.new_request_id()
    await state.update_data(text=caption, image=image, filename=filename, request_id=request_id)
    # پیش‌نمایش همان چیزی که گیرندگان می‌بینند، سپس پیام تأیید با دکمه‌ی ادامه.
    await message.answer_photo(BufferedInputFile(image, filename), caption=esc(caption or "🖼 پیش‌نمایش تصویر"))
    total = await msgs.count_users(session)
    await message.answer(
        f"<b>تأیید ارسال تصویر همگانی</b>\nگیرندگان: <b>{total}</b> کاربر\n"
        f"کپشن: {esc(caption) if caption else 'بدون متن'}\n\nارسال شود؟",
        reply_markup=kb([[btn(f"✅ ادامه و ارسال به {total} کاربر", "adm:msg:go")],
                         [btn("❌ انصراف", "adm:msg:c")]]))


@router.callback_query(F.data == "adm:msg:go")
async def broadcast_go(cb: CallbackQuery, session: AsyncSession, state: FSMContext,
                       auth: AuthContext, bot: Bot):
    data = await state.get_data()
    text, image = data.get("text"), data.get("image")
    request_id = data.get("request_id")
    if not text and not image:
        await cb.answer("ابتدا متن یا تصویر پیام را بفرستید.", show_alert=True)
        return
    await state.clear()
    try:
        result = await msgs.broadcast(bot, session, text or "", image=image, request_id=request_id,
                                      actor_user_id=auth.user_id, actor_telegram_id=auth.telegram_id)
    except msgs.MessageError as exc:
        await show(cb, f"⚠️ {esc(str(exc))}", kb([_home_row()]))
        return
    await session.commit()
    note = "این پیام قبلاً ارسال شده بود و دوباره فرستاده نشد." if result.get("duplicate") else ""
    await show(cb, ("<b>📢 نتیجه‌ی ارسال همگانی</b>\n" + (note + "\n" if note else "")
                    + msgs.summary_text(result)), kb([_home_row()]))


# ---------- پیام خصوصی ----------
@router.callback_query(F.data == "adm:msg:p")
async def private_start(cb: CallbackQuery, state: FSMContext):
    await state.set_state(AdminStates.private_code)
    await state.update_data(request_id=msgs.new_request_id())
    await show(cb, "✉️ <b>پیام خصوصی</b>\nکد شخصی دائمی کاربر را بفرستید (مثلاً AB12CD34):",
               kb([[btn("❌ انصراف", "adm:msg:c")]]))


@router.message(AdminStates.private_code, F.text)
async def private_code(message: Message, session: AsyncSession, state: FSMContext):
    u = await user_service.find_user_by_code(session, message.text)
    if u is None:
        await message.answer("⚠️ کاربری با این کد پیدا نشد. دوباره بفرستید یا «🏠 منوی اصلی» را بزنید.",
                             reply_markup=kb([[btn("❌ انصراف", "adm:msg:c")]]))
        return
    await state.set_state(AdminStates.private_text)
    await state.update_data(uid=u.id, text=None, image=None, filename=None)
    await message.answer(f"<b>✉️ پیام خصوصی</b>\nگیرنده:\n{_recipient_text(u)}\n\n{COMPOSE_HINT}",
                         reply_markup=kb([[btn("❌ انصراف", "adm:msg:c")]]))


@router.message(AdminStates.private_text, F.text)
async def private_confirm(message: Message, session: AsyncSession, state: FSMContext):
    try:
        text = msgs.clean_text(message.text)
    except msgs.MessageError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}\nدوباره بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", "adm:msg:c")]]))
        return
    data = await state.get_data()
    u = await session.get(User, int(data.get("uid") or 0))
    if u is None or not data.get("uid"):
        await state.clear()
        await message.answer("کاربر پیدا نشد.", reply_markup=kb([_home_row()]))
        return
    await state.update_data(text=text, image=None, filename=None)
    preview = text if len(text) <= 600 else text[:600] + "…"
    await message.answer(
        f"<b>تأیید پیام خصوصی</b>\nگیرنده:\n{_recipient_text(u)}\n\n{esc(preview)}\n\nارسال شود؟",
        reply_markup=kb([[btn("✅ ارسال پیام", "adm:msg:pg")], [btn("❌ انصراف", "adm:msg:c")]]))


@router.message(AdminStates.private_text, F.photo | F.document)
async def private_photo(message: Message, session: AsyncSession, state: FSMContext, bot: Bot):
    try:
        image, filename = await _read_image(message, bot)
        caption = msgs.clean_caption(message.caption)
    except msgs.MessageError as exc:
        await message.answer(f"⚠️ {esc(str(exc))}\nدوباره بفرستید.",
                             reply_markup=kb([[btn("❌ انصراف", "adm:msg:c")]]))
        return
    data = await state.get_data()
    u = await session.get(User, int(data.get("uid") or 0))
    if u is None or not data.get("uid"):
        await state.clear()
        await message.answer("کاربر پیدا نشد.", reply_markup=kb([_home_row()]))
        return
    await state.update_data(text=caption, image=image, filename=filename)
    await message.answer_photo(BufferedInputFile(image, filename), caption=esc(caption or "🖼 پیش‌نمایش تصویر"))
    await message.answer(
        f"<b>تأیید پیام تصویری</b>\nگیرنده:\n{_recipient_text(u)}\n\n"
        f"کپشن: {esc(caption) if caption else 'بدون متن'}\n\nارسال شود؟",
        reply_markup=kb([[btn("✅ ارسال پیام", "adm:msg:pg")], [btn("❌ انصراف", "adm:msg:c")]]))


@router.callback_query(F.data == "adm:msg:pg")
async def private_send(cb: CallbackQuery, session: AsyncSession, state: FSMContext,
                       auth: AuthContext, bot: Bot):
    data = await state.get_data()
    text, image, uid, request_id = data.get("text"), data.get("image"), data.get("uid"), data.get("request_id")
    if (not text and not image) or not uid:
        await cb.answer("ابتدا گیرنده و متن یا تصویر پیام را مشخص کنید.", show_alert=True)
        return
    await state.clear()
    u = await session.get(User, int(uid))
    if u is None:
        await show(cb, "کاربر پیدا نشد.", kb([_home_row()]))
        return
    try:
        result = await msgs.send_private(bot, session, u, text or "", image=image, request_id=request_id,
                                         actor_user_id=auth.user_id, actor_telegram_id=auth.telegram_id)
    except msgs.MessageError as exc:
        await show(cb, f"⚠️ {esc(str(exc))}", kb([_home_row()]))
        return
    await session.commit()
    if result.get("duplicate"):
        note = "این پیام قبلاً ارسال شده بود و دوباره فرستاده نشد."
    elif result["ok"]:
        note = "✅ پیام با موفقیت ارسال شد."
    else:
        note = f"⚠️ ارسال ناموفق بود: {esc(result.get('error') or 'خطای تلگرام')}"
    await show(cb, f"<b>✉️ نتیجه‌ی پیام خصوصی</b>\nگیرنده:\n{_recipient_text(u)}\n\n{note}",
               kb([_home_row()]))


def build_router() -> Router:
    return reusable(router)
