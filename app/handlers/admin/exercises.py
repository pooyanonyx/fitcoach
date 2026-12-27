"""مدیریت کتابخانه‌ی حرکات و رسانه‌ها — فقط ادمین.

هر حرکت چهار خانه‌ی رسانه‌ی مستقل دارد: GIF، MP4، لینک ویدئو و تصویر. تغییر یکی بقیه را دست نمی‌زند.
منوی اصلی چهار مسیر مستقیم دارد (افزودن GIF / MP4 / لینک / عکس): نوع → انتخاب حرکت → ارسال فایل یا لینک.
جریان «تکمیل ناقص‌ها» حرکات بدون آن نوع را یکی‌یکی جلو می‌آورد.
آیکون و برچسب هر نوع فقط از exercise_service (KIND_ICON / KIND_LABEL) خوانده می‌شود تا نوعی جا نیفتد.
"""
from __future__ import annotations

import io
import logging

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.bot.keyboards import menus as M
from app.bot.states import ExerciseAdminStates as S
from app.config import Settings
from app.database.models import Exercise, Role
from app.handlers.helpers import PER_PAGE, arg, btn, kb, pager, reusable, show
from app.security.authorization import AuthContext
from app.services import exercise_service as es, gif, library_service as lib, settings_service as cfg
from app.services.notification_service import send_exercise_media
from app.services.storage import LocalStorage
from app.utils.text import esc

log = logging.getLogger(__name__)
router = Router(name="admin_exercises")
router.message.filter(RoleFilter(Role.ADMIN))
router.callback_query.filter(RoleFilter(Role.ADMIN))
G = es.MUSCLE_GROUPS
ALL, SEARCH, LEGACY = 90, 91, 92
TG_DOWNLOAD_LIMIT = 20 * 1024 * 1024
ICON = es.KIND_ICON   # منبع واحد: هر چهار نوع (gif, image, mp4, url)
NAME = es.KIND_LABEL
# ترتیب و عنوان چهار دکمه‌ی اصلی منو
ADD_ORDER = ("gif", "mp4", "url", "image")
CUSTOM_FA = {"name": "نام", "group": "گروه", "gif": "GIF", "equipment": "تجهیزات", "instructions": "آموزش"}
LICENSE_NOTE = (
    "منبع: کتابخانه‌ی متن‌باز «exercise-library» (داده‌ی ExerciseDB).\n"
    "⚠️ طبق README مخزن، مجوز MIT اعلام شده، اما فایل LICENSE در مخزن وجود ندارد و مبدأ و مجوز GIFها مشخص نیست. "
    "برای استفاده‌ی تجاری، مجوز را خودتان بررسی کنید؛ هر GIF را می‌توانید با رسانه‌ی خودتان جایگزین یا حذف کنید.")
ADD_TITLE = {"gif": "افزودن GIF", "mp4": "افزودن MP4", "url": "افزودن لینک ویدئو", "image": "افزودن عکس"}


def _back(g: int, page: int) -> str:
    if g == SEARCH:
        return f"ax:r:{page}"
    if g == LEGACY:
        return f"ax:lg:{page}"
    return f"ax:g:{g}:{page}"


async def _fail(target, text: str):
    if isinstance(target, CallbackQuery):
        await target.answer(text, show_alert=True)
    else:
        await target.answer(text)


# ======================= خانه =======================
async def _home(target, session: AsyncSession, toast: str | None = None, auth: AuthContext | None = None):
    st = await es.stats(session)
    rows = [[btn(f"➕ {ADD_TITLE[k]}", f"ax:ap:{k}") for k in pair] for pair in (ADD_ORDER[:2], ADD_ORDER[2:])]
    rows.append([btn("🗂 مرور گروه‌ها", "ax:G"), btn("🔍 جستجو", "ax:s")])
    rows.append([btn("🆕 حرکت جدید", "ax:new")])
    fill = [btn(f"{ICON[k]} تکمیل {NAME[k]} ({st['no_' + k]})", f"ax:qu:{k}") for k in ADD_ORDER if st["no_" + k]]
    rows += [fill[i:i + 2] for i in range(0, len(fill), 2)]
    if st["legacy"]:
        rows.append([btn(f"📥 حرکات اختصاصیِ قدیمی مربیان ({st['legacy']})", "ax:lg:0")])
    tools = [btn("ℹ️ کتابخانه‌ی پیش‌فرض", "ax:info")]
    if st["disabled"]:
        tools.insert(0, btn(f"♻️ غیرفعال‌شده‌ها ({st['disabled']})", "ax:dis:0"))
    rows.append(tools)
    bank = (await es.list_bank(session, auth, limit=1))[1] if auth else 0
    if bank:
        rows.append([btn(f"📦 بانک کامل حرکات ({bank})", "ax:bk:0")])
    rows.append([btn(M.BACK, "nav:home")])
    text = (f"<b>مدیریت کتابخانه‌ی حرکات</b>\nکل حرکات: <b>{st['total']}</b>\n"
            f"🎞 بدون GIF: {st['no_gif']}  |  🎬 بدون MP4: {st['no_mp4']}\n"
            f"👁 بدون لینک: {st['no_url']}  |  🖼 بدون عکس: {st['no_image']}\n\n"
            "برای افزودن رسانه یکی از چهار گزینه‌ی بالا را بزنید، سپس حرکت را انتخاب و فایل/لینک را بفرستید.\n"
            "فقط ادمین می‌تواند حرکت و رسانه را تغییر دهد؛ مربی‌ها فقط انتخاب و مشاهده می‌کنند.")
    await show(target, text, kb(rows), toast)


@router.message(F.text == M.A_LIBRARY)
async def library_menu(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _home(message, session, auth=auth)


@router.callback_query(F.data == "ax:home")
async def home_cb(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _home(cb, session, auth=auth)


# ======================= فهرست‌ها =======================
@router.callback_query(F.data == "ax:G")
async def groups(cb: CallbackQuery):
    rows = [[btn("📚 همه‌ی حرکات", f"ax:g:{ALL}:0")]]
    for i in range(0, len(G), 2):
        rows.append([btn(G[j], f"ax:g:{j}:0") for j in (i, i + 1) if j < len(G)])
    rows.append([btn("⬅️ بازگشت", "ax:home")])
    await show(cb, "گروه عضلانی را انتخاب کنید:", kb(rows))


async def _list(target, session, g: int, page: int, q: str | None = None):
    if g == SEARCH:
        rows, total = await es.search(session, query=q or "", offset=page * PER_PAGE, limit=PER_PAGE)
        title, pg = f"نتایج «{esc(q or '')}»", "ax:r"
    elif 0 <= g < len(G):
        rows, total = await es.search(session, group=G[g], offset=page * PER_PAGE, limit=PER_PAGE)
        title, pg = esc(G[g]), f"ax:g:{g}"
    else:
        g = ALL
        rows, total = await es.search(session, offset=page * PER_PAGE, limit=PER_PAGE)
        title, pg = "همه‌ی حرکات", f"ax:g:{ALL}"
    buttons = [[btn(f"{e.name}  {es.media_badges(e) or '—'}", f"ax:x:{e.id}:{g}:{page}")] for e in rows]
    buttons.append(pager(pg, page, total))
    buttons.append([btn("⬅️ گروه‌ها", "ax:G"), btn("🏠 خانه", "ax:home")])
    await show(target, f"<b>{title}</b> ({total})\n🎞 GIF  🖼 عکس  🎬 MP4  👁 لینک  (— = بدون رسانه)" if total
               else f"<b>{title}</b>\nحرکتی پیدا نشد.", kb([b for b in buttons if b]))


@router.callback_query(F.data.startswith("ax:g:"))
async def group_list(cb: CallbackQuery, session: AsyncSession):
    await _list(cb, session, arg(cb, 2), arg(cb, 3))


@router.callback_query(F.data == "ax:s")
async def search_ask(cb: CallbackQuery, state: FSMContext):
    await state.set_state(S.search)
    await state.update_data(ax_pick=None)
    await show(cb, "🔍 بخشی از نام حرکت را بفرستید:", kb([[btn("⬅️ بازگشت", "ax:home")]]))


@router.message(S.search, F.text)
async def search_run(message: Message, session: AsyncSession, state: FSMContext):
    q = " ".join(message.text.split())[:60]
    _, total = await es.search(session, query=q, limit=1)
    if not total:
        await message.answer(f"چیزی برای «{esc(q)}» پیدا نشد؛ عبارت دیگری بفرستید.",
                             reply_markup=kb([[btn("⬅️ بازگشت", "ax:home")]]))
        return
    await state.set_state(None)
    await state.update_data(ax_q=q)
    pick = (await state.get_data()).get("ax_pick")
    if pick in es.KINDS:
        await _pick_list(message, session, pick, SEARCH, 0, q)
        return
    await _list(message, session, SEARCH, 0, q)


@router.callback_query(F.data.startswith("ax:r:"))
async def search_page(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    await _list(cb, session, SEARCH, arg(cb, 2), (await state.get_data()).get("ax_q"))


@router.callback_query(F.data.startswith("ax:lg:"))
async def legacy_list(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    page = arg(cb, 2)
    rows, total = await es.list_legacy(session, auth, offset=page * PER_PAGE, limit=PER_PAGE)
    buttons = [[btn(f"{e.name} · مربی #{e.coach_id}", f"ax:x:{e.id}:{LEGACY}:{page}")] for e in rows]
    buttons.append(pager("ax:lg", page, total))
    buttons.append([btn("🏠 خانه", "ax:home")])
    await show(cb, "<b>حرکات اختصاصیِ قدیمی مربیان</b>\nدر کتابخانه‌ی مربیان دیده نمی‌شوند؛ هر کدام را می‌توانید "
                   "به کتابخانه‌ی مرکزی منتقل یا حذف کنید.", kb([b for b in buttons if b]))


# ======================= افزودن مستقیم از منو: نوع → حرکت → فایل/لینک =======================
async def _pick_list(target, session: AsyncSession, kind: str, g: int, page: int, q: str | None = None):
    """فهرست انتخاب حرکت برای افزودن/جایگزینی یک نوع رسانه. ✅ = این نوع دارد، ➕ = ندارد."""
    if g == SEARCH:
        rows, total = await es.search(session, query=q or "", offset=page * PER_PAGE, limit=PER_PAGE)
        title = f"نتایج «{esc(q or '')}»"
    elif 0 <= g < len(G):
        rows, total = await es.search(session, group=G[g], offset=page * PER_PAGE, limit=PER_PAGE)
        title = esc(G[g])
    else:
        g = ALL
        rows, total = await es.search(session, offset=page * PER_PAGE, limit=PER_PAGE)
        title = "همه‌ی حرکات"
    buttons = [[btn(f"{'✅' if es.has_kind(e, kind) else '➕'} {e.name}", f"ax:ma:{kind}:{e.id}:{g}:{page}")]
               for e in rows]
    buttons.append(pager(f"ax:ag:{kind}:{g}", page, total))
    buttons.append([btn("⬅️ گروه‌ها", f"ax:ap:{kind}"), btn("🏠 خانه", "ax:home")])
    head = f"{ICON[kind]} <b>{ADD_TITLE[kind]}</b>\n"
    await show(target, head + (f"<b>{title}</b> ({total})\nحرکت را انتخاب کنید (✅ = دارد و جایگزین می‌شود، ➕ = ندارد):"
                               if total else f"<b>{title}</b>\nحرکتی پیدا نشد."), kb([b for b in buttons if b]))


@router.callback_query(F.data.startswith("ax:ap:"))
async def pick_start(cb: CallbackQuery, state: FSMContext):
    kind = cb.data.split(":")[2]
    if kind not in es.KINDS:
        await cb.answer("نامعتبر.", show_alert=True)
        return
    await state.clear()
    rows = [[btn("📚 همه‌ی حرکات", f"ax:ag:{kind}:{ALL}:0"), btn("🔍 جستجو", f"ax:as:{kind}")]]
    for i in range(0, len(G), 2):
        rows.append([btn(G[j], f"ax:ag:{kind}:{j}:0") for j in (i, i + 1) if j < len(G)])
    rows.append([btn("⬅️ بازگشت", "ax:home")])
    await show(cb, f"{ICON[kind]} <b>{ADD_TITLE[kind]}</b>\nگام ۱: گروه عضلانیِ حرکت را انتخاب کنید یا جستجو کنید:", kb(rows))


@router.callback_query(F.data.startswith("ax:ag:"))
async def pick_list(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    kind = cb.data.split(":")[2]
    if kind not in es.KINDS:
        await cb.answer("نامعتبر.", show_alert=True)
        return
    g = arg(cb, 3, ALL)
    q = (await state.get_data()).get("ax_q") if g == SEARCH else None
    await _pick_list(cb, session, kind, g, arg(cb, 4), q)


@router.callback_query(F.data.startswith("ax:as:"))
async def pick_search(cb: CallbackQuery, state: FSMContext):
    kind = cb.data.split(":")[2]
    if kind not in es.KINDS:
        await cb.answer("نامعتبر.", show_alert=True)
        return
    await state.set_state(S.search)
    await state.update_data(ax_pick=kind)
    await show(cb, f"{ICON[kind]} <b>{ADD_TITLE[kind]}</b>\n🔍 بخشی از نام حرکت را بفرستید:",
               kb([[btn("⬅️ بازگشت", f"ax:ap:{kind}")]]))


# ======================= جزئیات حرکت =======================
def _mb(size: int) -> str:
    return f" ({size / 1048576:.1f} MB)" if size else ""


async def _detail(target, session, auth, ex_id: int, g: int, page: int, toast: str | None = None):
    ex = await es.get_for_admin(session, auth, ex_id)
    if ex is None:
        await _fail(target, "حرکت پیدا نشد.")
        return
    legacy = ex.coach_id is not None
    text = [f"<b>{esc(ex.name)}</b>", f"گروه: {esc(ex.muscle_group)}"]
    if legacy:
        text.append(f"⚠️ اختصاصیِ قدیمیِ مربی #{ex.coach_id} (در کتابخانه‌ی مربیان نیست)")
    if ex.source:
        mine = [CUSTOM_FA[f] for f in sorted(ex.customized_fields) if f in CUSTOM_FA]
        text.append("📚 از کتابخانه‌ی پیش‌فرض" + (f" · ✏️ شخصی‌سازی‌شده: {'، '.join(mine)}" if mine else ""))
    if ex.equipment:
        text.append(f"🧰 تجهیزات: {esc(es.equipment_text(ex))}")
    if ex.instructions:
        text.append(f"📝 آموزش متنی: ✅ ({len(ex.instructions.splitlines())} مرحله)")
    sizes = {"gif": ex.gif_size, "image": ex.image_size, "mp4": ex.video_size}
    for kind in es.KINDS:
        if kind == "url":
            val = f"<code>{esc(ex.video_url)}</code>" if ex.video_url else "❌"
        else:
            val = ("✅" + _mb(sizes[kind])) if es.has_kind(ex, kind) else "❌"
        text.append(f"{ICON[kind]} {NAME[kind]}: {val}")
    ctx = f"{g}:{page}"
    rows = [[btn("▶️ پیش‌نمایش همه (مثل دید مربی)", f"ax:pv:{ex.id}")]] if ex.has_media else []
    for kind in es.KINDS:  # هر نوع مستقل: افزودن/جایگزینی، پیش‌نمایش، حذف
        has = es.has_kind(ex, kind)
        line = [btn(f"{ICON[kind]} {NAME[kind]}: {'جایگزینی' if has else 'افزودن'}", f"ax:ma:{kind}:{ex.id}:{ctx}")]
        if has:
            line += [btn("▶️", f"ax:pk:{kind}:{ex.id}"), btn("🗑", f"ax:md:{kind}:{ex.id}:{ctx}")]
        rows.append(line)
    if legacy:
        rows.append([btn("📥 انتقال به کتابخانه‌ی مرکزی", f"ax:ad:{ex.id}")])
    rows.append([btn("🧰 تجهیزات", f"ax:eq:{ex.id}:{ctx}"), btn("📝 آموزش متنی", f"ax:in:{ex.id}:{ctx}")])
    rows.append([btn("✏️ نام", f"ax:rn:{ex.id}:{ctx}"), btn("🗂 گروه", f"ax:gr:{ex.id}:{ctx}"),
                 btn("⛔ غیرفعال‌سازی" if ex.source else "🗑 حذف حرکت", f"ax:del:{ex.id}:{ctx}")])
    if not legacy:
        extra = []
        if not ex.source:
            extra.append(btn("⛔ غیرفعال‌سازی", f"ax:off:{ex.id}"))
        rows.append(extra)
    rows.append([btn("⬅️ بازگشت", _back(g, page))])
    await show(target, "\n".join(text), kb(rows), toast)


@router.callback_query(F.data.startswith("ax:x:"))
async def detail(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.clear()
    await _detail(cb, session, auth, arg(cb, 2), arg(cb, 3, ALL), arg(cb, 4))


@router.callback_query(F.data.startswith("ax:pv:"))
async def preview(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot, files: LocalStorage):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await send_exercise_media(bot, files, cb.message.chat.id, ex)
    await cb.answer()


@router.callback_query(F.data.startswith("ax:pk:"))
async def preview_kind(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, bot: Bot, files: LocalStorage):
    kind = cb.data.split(":")[2]
    ex = await es.get_for_admin(session, auth, arg(cb, 3))
    if ex is None or kind not in es.KINDS:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await send_exercise_media(bot, files, cb.message.chat.id, ex, only=kind)
    await cb.answer()


# ======================= افزودن/جایگزینی رسانه =======================
async def _prompt_media(target, ex: Exercise, kind: str, *, queue: bool, left: int | None, g: int, page: int):
    ask = {
        "url": "لینک ویدئو را بفرستید (با http:// یا https:// شروع شود).",
        "gif": ("فایل <b>GIF</b> را بفرستید.\n💡 برای حفظ GIF واقعی (و تصویر داخل PDF) آن را به‌صورت <b>File</b> "
                "(Document) بفرستید؛ ارسال عادی هم پذیرفته می‌شود."),
        "image": ("<b>تصویر</b> (JPG، JPEG یا PNG) را بفرستید.\n💡 برای حفظ کیفیت، به‌صورت <b>File</b> (Document) "
                  "بفرستید؛ ارسال عادی (فشرده) هم پذیرفته می‌شود. حداکثر ۱۰MB."),
        "mp4": "فایل <b>MP4</b> را بفرستید (حداکثر ۲۰MB).",
    }[kind]
    has = es.has_kind(ex, kind)
    head = f"<b>{esc(ex.name)}</b> · {esc(ex.muscle_group)}"
    if queue and left is not None:
        head += f"\nباقی‌مانده: {left}"
    if has and not queue:
        head += f"\n(مقدار فعلی {NAME[kind]} با ارسال جدید <b>جایگزین</b> می‌شود)"
    rows = []
    if queue:
        rows.append([btn("⏭ رد شدن", "ax:skip"), btn("⏹ پایان", "ax:home")])
    else:
        rows.append([btn("⬅️ انصراف", f"ax:x:{ex.id}:{g}:{page}")])
    await show(target, f"{head}\n\n{ask}", kb(rows))


async def _begin(target, session, state: FSMContext, ex: Exercise, kind: str, *, queue: bool, skipped: list[int],
                 g: int = ALL, page: int = 0):
    await state.set_state(S.url if kind == "url" else S.media)
    await state.update_data(ax_ex=ex.id, ax_kind=kind, ax_queue=queue, ax_skipped=skipped, ax_g=g, ax_page=page)
    left = None
    if queue:
        _, left = await es.search(session, missing=kind, limit=1)
    await _prompt_media(target, ex, kind, queue=queue, left=left, g=g, page=page)


@router.callback_query(F.data.startswith("ax:ma:"))
async def media_add(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    kind = cb.data.split(":")[2]
    ex = await es.get_for_admin(session, auth, arg(cb, 3))
    if ex is None or kind not in es.KINDS:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await _begin(cb, session, state, ex, kind, queue=False, skipped=[], g=arg(cb, 4, ALL), page=arg(cb, 5))


@router.callback_query(F.data.startswith("ax:qu:"))
async def queue_start(cb: CallbackQuery, session: AsyncSession, state: FSMContext):
    kind = cb.data.split(":")[2]
    ex = await es.next_missing(session, kind) if kind in es.KINDS else None
    if ex is None:
        await cb.answer("همه تکمیل است ✅", show_alert=True)
        return
    await _begin(cb, session, state, ex, kind, queue=True, skipped=[])


async def _after_save(target, session, auth, state: FSMContext, ex: Exercise, kind: str, data: dict):
    """بعد از ذخیره: در حالت صف حرکت بعدی؛ وگرنه بازگشت به جزئیات."""
    if data.get("ax_queue"):
        nxt = await es.next_missing(session, kind, data.get("ax_skipped") or [])
        if nxt is not None:
            await target.answer(f"✅ {NAME[kind]} «{esc(ex.name)}» ذخیره شد.")
            await _begin(target, session, state, nxt, kind, queue=True, skipped=data.get("ax_skipped") or [])
            return
        await state.clear()
        await target.answer(f"🎉 {NAME[kind]} همه‌ی حرکات (به‌جز ردشده‌ها) تکمیل شد.")
        await _home(target, session, auth=auth)
        return
    await state.clear()
    await _detail(target, session, auth, ex.id, data.get("ax_g", ALL), data.get("ax_page", 0), toast=None)


@router.message(S.url, F.text)
async def url_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    ex = await es.get_for_admin(session, auth, data.get("ax_ex") or 0)
    if ex is None:
        await state.clear()
        await message.answer("حرکت پیدا نشد.")
        return
    try:
        await es.set_url(session, auth, ex, message.text)
    except es.ExerciseError as exc:
        await message.answer(f"❌ {exc}\nدوباره بفرستید.", reply_markup=_media_nav(data, ex.id, "url"))
        return
    await message.answer(f"✅ لینک «{esc(ex.name)}» ذخیره شد.")
    await _after_save(message, session, auth, state, ex, "url", data)


def _media_nav(data: dict, ex_id: int, kind: str):
    """دکمه‌های ناوبری جریان افزودن رسانه (صف یا افزودن تک)."""
    if data.get("ax_queue"):
        return kb([[btn("⏭ رد شدن", "ax:skip"), btn("⏹ پایان", "ax:home")]])
    g, page = data.get("ax_g", ALL), data.get("ax_page", 0)
    return kb([[btn("⬅️ انصراف", f"ax:x:{ex_id}:{g}:{page}")]])


def _pick_upload(message: Message, kind: str):
    """(شیء تلگرام، file_id قابل‌استفاده‌ی مجدد یا None). file_id سند برای ارسال به‌عنوان انیمیشن/عکس مطمئن نیست."""
    doc = message.document
    mime = ((doc.mime_type or "") if doc else "").lower()
    if kind == "gif":
        if message.animation:
            return message.animation, message.animation.file_id
        if doc and mime in ("image/gif", "video/mp4"):
            return doc, None
    elif kind == "mp4":
        if message.video:
            return message.video, message.video.file_id
        if doc and mime == "video/mp4":
            return doc, None
    elif kind == "image":
        if message.photo:
            best = message.photo[-1]  # بزرگ‌ترین اندازه
            return best, best.file_id
        if doc and mime in ("image/jpeg", "image/jpg", "image/png"):
            return doc, None
    return None, None


@router.message(S.media)
async def media_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext,
                     bot: Bot, files: LocalStorage, settings: Settings):
    data = await state.get_data()
    kind = data.get("ax_kind")
    ex = await es.get_for_admin(session, auth, data.get("ax_ex") or 0)
    if ex is None or kind not in es.FILE_KINDS:
        await state.clear()
        await message.answer("حرکت پیدا نشد.")
        return
    obj, file_id = _pick_upload(message, kind)
    if obj is None:
        hint = {"gif": "GIF (یا MP4 کوتاه)", "mp4": "MP4", "image": "تصویر JPG یا PNG"}[kind]
        await message.answer(f"❌ فرمت پذیرفته نمی‌شود؛ {hint} بفرستید.",
                             reply_markup=_media_nav(data, ex.id, kind))
        return
    limit = min(await cfg.get_value(session, "max_upload_mb") * 1048576, TG_DOWNLOAD_LIMIT)
    if kind == "image":
        limit = min(limit, es.MAX_IMAGE_BYTES)
    if (obj.file_size or 0) > limit:
        await message.answer(f"❌ حجم فایل بیشتر از {limit // 1048576}MB است؛ فایل کوچک‌تری بفرستید.",
                             reply_markup=_media_nav(data, ex.id, kind))
        return
    try:
        buf = io.BytesIO()
        await bot.download(obj.file_id, destination=buf)
    except TelegramAPIError as exc:
        log.warning("دانلود رسانه ناموفق: %s", exc)
        await message.answer("❌ دریافت فایل از تلگرام ناموفق بود؛ دوباره بفرستید.",
                             reply_markup=_media_nav(data, ex.id, kind))
        return
    raw = buf.getvalue()
    ftype = es.detect_file_type(raw)  # نوع واقعی از محتوا؛ نه پسوند یا MIME ادعایی
    if ftype not in es.ACCEPTS[kind]:
        await message.answer(f"❌ محتوای فایل برای «{NAME[kind]}» معتبر نیست"
                             f"{' (فایل خراب یا نوع دیگر)' if ftype is None else f' (نوع تشخیص‌داده‌شده: {ftype})'}.",
                             reply_markup=_media_nav(data, ex.id, kind))
        return
    note = ""
    if ftype == "gif":
        info = gif.inspect(raw)
        if info is None:
            await message.answer("❌ فایل GIF ناقص یا خراب است؛ نسخه‌ی سالم را به‌صورت File بفرستید.",
                                 reply_markup=_media_nav(data, ex.id, kind))
            return
        if info.frames == 1:
            note = "\n⚠️ این GIF فقط یک فریم دارد و مثل عکس ثابت دیده می‌شود."
    rel = files.new_path(es.FOLDER[kind], ftype)
    files.write(rel, raw)
    try:
        await es.set_file(session, files, auth, ex, kind, path=rel, file_id=file_id, size=len(raw))
    except Exception:
        files.delete(rel)  # فایل یتیم نماند
        raise
    await message.answer(f"✅ {NAME[kind]} «{esc(ex.name)}» ذخیره شد.{note}")
    await _after_save(message, session, auth, state, ex, kind, data)


@router.callback_query(F.data == "ax:skip")
async def queue_skip(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    kind, skipped = data.get("ax_kind"), list(data.get("ax_skipped") or [])
    if not data.get("ax_queue") or kind not in es.KINDS:
        await cb.answer()
        return
    skipped.append(data.get("ax_ex"))
    nxt = await es.next_missing(session, kind, skipped)
    if nxt is None:
        await state.clear()
        await cb.message.answer("پایان فهرست؛ موردی باقی نمانده است.")
        await _home(cb, session, auth=auth)
        return
    await _begin(cb, session, state, nxt, kind, queue=True, skipped=skipped)


# ======================= حذف رسانه =======================
@router.callback_query(F.data.startswith("ax:md:"))
async def media_del_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    kind = cb.data.split(":")[2]
    ex = await es.get_for_admin(session, auth, arg(cb, 3))
    if ex is None or kind not in es.KINDS:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    ctx = f"{arg(cb, 4, ALL)}:{arg(cb, 5)}"
    await show(cb, f"{NAME[kind]} «{esc(ex.name)}» حذف شود؟ (رسانه‌های دیگر حرکت دست‌نخورده می‌مانند)",
               kb([[btn("🗑 بله، حذف", f"ax:mdy:{kind}:{ex.id}:{ctx}"), btn("انصراف", f"ax:x:{ex.id}:{ctx}")]]))


@router.callback_query(F.data.startswith("ax:mdy:"))
async def media_del_do(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, files: LocalStorage):
    kind = cb.data.split(":")[2]
    ex = await es.get_for_admin(session, auth, arg(cb, 3))
    if ex is None or kind not in es.KINDS:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await es.clear_kind(session, files, auth, ex, kind)
    await _detail(cb, session, auth, ex.id, arg(cb, 4, ALL), arg(cb, 5), toast=f"{NAME[kind]} حذف شد")


# ======================= نام / گروه / حذف / انتقال =======================
@router.callback_query(F.data.startswith("ax:rn:"))
async def rename_ask(cb: CallbackQuery, state: FSMContext):
    await state.set_state(S.rename)
    await state.update_data(ax_ex=arg(cb, 2), ax_g=arg(cb, 3, ALL), ax_page=arg(cb, 4), ax_queue=False)
    await show(cb, "نام جدید حرکت را بفرستید:", kb([[btn("⬅️ انصراف", f"ax:x:{arg(cb, 2)}:{arg(cb, 3, ALL)}:{arg(cb, 4)}")]]))


@router.message(S.rename, F.text)
async def rename_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    ex = await es.get_for_admin(session, auth, data.get("ax_ex") or 0)
    if ex is None:
        await state.clear()
        await message.answer("حرکت پیدا نشد.")
        return
    try:
        await es.rename(session, auth, ex, message.text)
    except es.ExerciseError as exc:
        g, page = data.get("ax_g", ALL), data.get("ax_page", 0)
        await message.answer(f"❌ {exc}\nدوباره بفرستید.",
                             reply_markup=kb([[btn("⬅️ انصراف", f"ax:x:{ex.id}:{g}:{page}")]]))
        return
    await state.clear()
    await _detail(message, session, auth, ex.id, data.get("ax_g", ALL), data.get("ax_page", 0))


@router.callback_query(F.data.startswith("ax:gr:"))
async def group_pick(cb: CallbackQuery):
    ex_id, ctx = arg(cb, 2), f"{arg(cb, 3, ALL)}:{arg(cb, 4)}"
    rows = [[btn(G[j], f"ax:gs:{ex_id}:{j}:{ctx}") for j in (i, i + 1) if j < len(G)] for i in range(0, len(G), 2)]
    rows.append([btn("⬅️ انصراف", f"ax:x:{ex_id}:{ctx}")])
    await show(cb, "گروه عضلانی جدید:", kb(rows))


@router.callback_query(F.data.startswith("ax:gs:"))
async def group_set(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    gi = arg(cb, 3, -1)
    if ex is None or not 0 <= gi < len(G):
        await cb.answer("نامعتبر.", show_alert=True)
        return
    await es.set_group(session, auth, ex, G[gi])
    await _detail(cb, session, auth, ex.id, arg(cb, 4, ALL), arg(cb, 5), toast="گروه تغییر کرد")


@router.callback_query(F.data.startswith("ax:del:"))
async def delete_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    ctx = f"{arg(cb, 3, ALL)}:{arg(cb, 4)}"
    if ex.source:
        text = (f"«{esc(ex.name)}» غیرفعال شود؟\nدر کتابخانه‌ی مربیان دیده نمی‌شود، برنامه‌های قبلی سالم می‌مانند و "
                "رسانه‌ها و تغییرات شما حفظ می‌شود. همگام‌سازی کتابخانه دوباره فعالش نمی‌کند؛ از «♻️ غیرفعال‌شده‌ها» "
                "هر وقت بخواهید برمی‌گردد.")
        yes = "⛔ بله، غیرفعال شود"
    else:
        text = (f"حذف «{esc(ex.name)}»؟\nاگر در برنامه‌ای استفاده شده باشد فقط از کتابخانه پنهان می‌شود و "
                "تاریخچه‌ی برنامه‌ها حفظ می‌ماند؛ فایل‌های رسانه‌اش پاک می‌شوند.")
        yes = "🗑 بله، حذف"
    await show(cb, text, kb([[btn(yes, f"ax:dly:{ex.id}:{ctx}"), btn("انصراف", f"ax:x:{ex.id}:{ctx}")]]))


@router.callback_query(F.data.startswith("ax:dly:"))
async def delete_do(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, files: LocalStorage):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    res = await es.delete_exercise(session, files, auth, ex)
    await _home(cb, session, toast="غیرفعال شد" if res == "disabled" else "حذف شد", auth=auth)


@router.callback_query(F.data.startswith("ax:ad:"))
async def adopt(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    try:
        await es.adopt(session, auth, ex)
    except es.ExerciseError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await _detail(cb, session, auth, ex.id, ALL, 0, toast="به کتابخانه‌ی مرکزی منتقل شد")


# ======================= تجهیزات و آموزش متنی =======================
async def _equipment_screen(target, ex: Exercise, ctx: str, toast: str | None = None):
    have, keys = set(es.equipment_list(ex)), es.EQUIPMENT_KEYS
    rows = [[btn(f"{'✅' if keys[j] in have else '▫️'} {es.EQUIPMENT_FA[keys[j]]}", f"ax:et:{ex.id}:{j}:{ctx}")
             for j in (i, i + 1) if j < len(keys)] for i in range(0, len(keys), 2)]
    rows.append([btn("✔️ پایان", f"ax:x:{ex.id}:{ctx}")])
    await show(target, f"🧰 تجهیزات «{esc(ex.name)}»\nبا زدن هر مورد، انتخاب/لغو می‌شود (ذخیره‌ی خودکار):", kb(rows), toast)


@router.callback_query(F.data.startswith("ax:eq:"))
async def equipment_open(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await _equipment_screen(cb, ex, f"{arg(cb, 3, ALL)}:{arg(cb, 4)}")


@router.callback_query(F.data.startswith("ax:et:"))
async def equipment_toggle(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    ex, i = await es.get_for_admin(session, auth, arg(cb, 2)), arg(cb, 3, -1)
    if ex is None or not 0 <= i < len(es.EQUIPMENT_KEYS):
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await es.toggle_equipment(session, auth, ex, es.EQUIPMENT_KEYS[i])
    await _equipment_screen(cb, ex, f"{arg(cb, 4, ALL)}:{arg(cb, 5)}")


@router.callback_query(F.data.startswith("ax:in:"))
async def instructions_ask(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    g, page = arg(cb, 3, ALL), arg(cb, 4)
    await state.set_state(S.instr)
    await state.update_data(ax_ex=ex.id, ax_g=g, ax_page=page, ax_queue=False)
    cur = "\n\n<b>متن فعلی:</b>\n" + esc(ex.instructions)[:1500] if ex.instructions else ""
    rows = [[btn("⬅️ انصراف", f"ax:x:{ex.id}:{g}:{page}")]]
    if ex.instructions:
        rows.insert(0, [btn("🗑 پاک کردن آموزش", f"ax:ic:{ex.id}:{g}:{page}")])
    await show(cb, f"📝 مراحل اجرای «{esc(ex.name)}» را بفرستید (هر مرحله در یک خط؛ شماره‌گذاری خودکار است).{cur}", kb(rows))


@router.message(S.instr, F.text)
async def instructions_save(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    ex = await es.get_for_admin(session, auth, data.get("ax_ex") or 0)
    if ex is None:
        await state.clear()
        await message.answer("حرکت پیدا نشد.")
        return
    try:
        await es.set_instructions(session, auth, ex, message.text)
    except es.ExerciseError as exc:
        await message.answer(f"❌ {exc}\nدوباره بفرستید.")
        return
    await state.clear()
    await _detail(message, session, auth, ex.id, data.get("ax_g", ALL), data.get("ax_page", 0))


@router.callback_query(F.data.startswith("ax:ic:"))
async def instructions_clear(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await state.clear()
    await es.set_instructions(session, auth, ex, None)
    await _detail(cb, session, auth, ex.id, arg(cb, 3, ALL), arg(cb, 4), toast="آموزش پاک شد")


# ======================= غیرفعال‌شده‌ها و کتابخانه‌ی پیش‌فرض =======================
@router.callback_query(F.data.startswith("ax:dis:"))
async def disabled_list(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    page = arg(cb, 2)
    rows, total = await es.list_disabled(session, auth, offset=page * PER_PAGE, limit=PER_PAGE)
    buttons = [[btn(f"♻️ {e.name}", f"ax:rs:{e.id}:{page}")] for e in rows]
    buttons.append(pager("ax:dis", page, total))
    buttons.append([btn("🏠 خانه", "ax:home")])
    await show(cb, "<b>حرکات غیرفعال‌شده</b>\nبا زدن هر حرکت، دوباره فعال می‌شود (با همان رسانه‌ها و تغییرات)." if total
               else "حرکت غیرفعالی وجود ندارد.", kb([b for b in buttons if b]))


@router.callback_query(F.data.startswith("ax:rs:"))
async def disabled_restore(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    ex = await es.get_disabled(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    if not es.is_persian(ex.name):
        await state.set_state(S.bank_name)
        await state.update_data(ax_ex=ex.id)
        await show(cb, f"برای فعال‌سازی «{esc(ex.name)}» نام فارسی آن را بفرستید:", kb([[btn("⬅️ انصراف", "ax:home")]]))
        return
    try:
        await es.restore(session, auth, ex)
    except es.ExerciseError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await _home(cb, session, toast=f"«{ex.name}» فعال شد", auth=auth)


async def _info(target, session: AsyncSession, settings: Settings, toast: str | None = None, extra: str = ""):
    st = await es.stats(session)
    try:
        _, man = lib.load_snapshot()
        snap = f"نسخه‌ی snapshot: <code>{man['commit'][:10]}</code> · {man['count']} حرکت · {man['fetched_at']}"
    except lib.LibraryError:
        snap = "snapshot در دسترس نیست."
    local, total = await lib.mirror_status(session)
    on = "فعال" if settings.default_library_enabled else "غیرفعال (DEFAULT_LIBRARY_ENABLED=false)"
    text = (f"<b>کتابخانه‌ی پیش‌فرض حرکات</b> — {on}\n{snap}\nحرکات پیش‌فرض: {st['library']} · غیرفعال‌شده: {st['disabled']}\n"
            f"GIFهای ذخیره‌شده‌ی محلی: {local} از {total}\n\n"
            "همگام‌سازی فقط فیلدهای دست‌نخورده را به‌روز می‌کند؛ نام/گروه/GIF/تجهیزات/آموزشی که شما تغییر داده‌اید، "
            "حرکات حذف‌شده و رسانه‌های افزوده‌ی شما بازنویسی نمی‌شوند.\n\n" + LICENSE_NOTE + (f"\n\n{extra}" if extra else ""))
    rows = [[btn("🔄 اعمال به‌روزرسانی کتابخانه", "ax:sync")]]
    if total > local:
        rows.append([btn("⬇️ ذخیره‌ی محلی GIFها (۴۰ تا)", "ax:mir")])
    rows.append([btn("🏠 خانه", "ax:home")])
    await show(target, text, kb(rows), toast)


@router.callback_query(F.data == "ax:info")
async def info(cb: CallbackQuery, session: AsyncSession, settings: Settings):
    await _info(cb, session, settings)


@router.callback_query(F.data == "ax:sync")
async def sync_now(cb: CallbackQuery, session: AsyncSession, settings: Settings):
    if not settings.default_library_enabled:
        await cb.answer("کتابخانه‌ی پیش‌فرض در تنظیمات غیرفعال است.", show_alert=True)
        return
    try:
        rep = await lib.sync_default_library(session)
    except lib.LibraryError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await _info(cb, session, settings, toast="همگام شد", extra=f"آخرین همگام‌سازی:\n{rep.summary()}")


@router.callback_query(F.data == "ax:mir")
async def mirror_now(cb: CallbackQuery, session: AsyncSession, settings: Settings, files: LocalStorage):
    await cb.answer("در حال دریافت…")
    ok, bad, _ = await lib.mirror_batch(session, files, limit=40)
    await _info(cb, session, settings, extra=f"این دسته: {ok} موفق" + (f"، {bad} ناموفق (بعداً دوباره تلاش می‌شود)" if bad else ""))


# ======================= حرکت جدید =======================
@router.callback_query(F.data == "ax:new")
async def new_ask(cb: CallbackQuery, state: FSMContext):
    await state.set_state(S.new_name)
    await show(cb, "نام حرکت جدید را بفرستید:", kb([[btn("⬅️ انصراف", "ax:home")]]))


@router.message(S.new_name, F.text)
async def new_name(message: Message, state: FSMContext):
    name = " ".join(message.text.split())
    if len(name) < 2:
        await message.answer("نام خیلی کوتاه است.")
        return
    await state.update_data(ax_name=name[:120])
    rows = [[btn(G[j], f"ax:ng:{j}") for j in (i, i + 1) if j < len(G)] for i in range(0, len(G), 2)]
    rows.append([btn("⬅️ انصراف", "ax:home")])
    await message.answer(f"گروه عضلانی «{esc(name)}»:", reply_markup=kb(rows))


@router.callback_query(S.new_name, F.data.startswith("ax:ng:"))
async def new_group(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    data = await state.get_data()
    gi = arg(cb, 2, -1)
    if not 0 <= gi < len(G) or not data.get("ax_name"):
        await cb.answer("نامعتبر.", show_alert=True)
        return
    try:
        ex = await es.create(session, auth, data["ax_name"], G[gi])
    except es.ExerciseError as exc:
        await cb.answer(str(exc), show_alert=True)
        return
    await state.clear()
    await _detail(cb, session, auth, ex.id, ALL, 0, toast="حرکت ثبت شد؛ حالا رسانه‌ها را اضافه کنید")


# ======================= غیرفعال‌سازی و بانک کامل =======================
@router.callback_query(F.data.startswith("ax:off:"))
async def disable_now(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    ex = await es.get_for_admin(session, auth, arg(cb, 2))
    if ex is None or ex.coach_id is not None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await es.disable(session, auth, ex)
    await _home(cb, session, toast="غیرفعال شد", auth=auth)


async def _bank(target, session, auth, state: FSMContext, page: int):
    q = (await state.get_data()).get("ax_bq")
    rows, total = await es.list_bank(session, auth, query=q, offset=page * PER_PAGE, limit=PER_PAGE)
    buttons = [[btn(e.name, f"ax:bp:{e.id}")] for e in rows]
    buttons.append(pager("ax:bk", page, total))
    buttons.append([btn("🏠 خانه", "ax:home")])
    await state.set_state(S.bank_search)
    await show(target, f"<b>بانک کامل حرکات</b> ({total})\nبرای جستجو بخشی از نام انگلیسی را بفرستید"
                       + (f" (فیلتر فعلی: {esc(q)})" if q else "") + ".", kb([b for b in buttons if b]))


@router.callback_query(F.data.startswith("ax:bk:"))
async def bank_page(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await _bank(cb, session, auth, state, arg(cb, 2))


@router.message(S.bank_search, F.text)
async def bank_search(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    await state.update_data(ax_bq=" ".join(message.text.split())[:60])
    await _bank(message, session, auth, state, 0)


@router.callback_query(F.data.startswith("ax:bp:"))
async def bank_pick(cb: CallbackQuery, session: AsyncSession, auth: AuthContext, state: FSMContext,
                    bot: Bot, files: LocalStorage):
    ex = await es.get_disabled(session, auth, arg(cb, 2))
    if ex is None:
        await cb.answer("پیدا نشد.", show_alert=True)
        return
    await cb.answer()
    if ex.has_gif:
        await send_exercise_media(bot, files, cb.message.chat.id, ex, only="gif")
    await state.set_state(S.bank_name)
    await state.update_data(ax_ex=ex.id)
    await cb.message.answer(f"برای فعال‌سازی «{esc(ex.name)}» نام فارسی آن را بفرستید:",
                            reply_markup=kb([[btn("⬅️ انصراف", "ax:home")]]))


@router.message(S.bank_name, F.text)
async def bank_activate(message: Message, session: AsyncSession, auth: AuthContext, state: FSMContext):
    ex = await es.get_disabled(session, auth, (await state.get_data()).get("ax_ex") or 0)
    if ex is None:
        await state.clear()
        await message.answer("حرکت پیدا نشد.")
        return
    try:
        await es.activate_from_bank(session, auth, ex, message.text)
    except es.ExerciseError as exc:
        await message.answer(f"❌ {exc}\nدوباره بفرستید.")
        return
    await state.clear()
    await _detail(message, session, auth, ex.id, ALL, 0)


def build_router() -> Router:
    return reusable(router)
