"""ارسال برنامه با لینک عمومی و حذف فوری. هر بار مالکیت برنامه بررسی می‌شود."""
from urllib.parse import quote

from aiogram import F, Router
from aiogram.types import CallbackQuery, CopyTextButton, InlineKeyboardButton
from sqlalchemy.ext.asyncio import AsyncSession

from app.bot.filters.role import RoleFilter
from app.database.models import Role
from app.handlers.helpers import arg, btn, current_coach, kb, reusable, show
from app.security.authorization import AuthContext
from app.services import plan_links, program_service as ps, subscription_service as subs
from app.utils.dates import as_utc, fmt_date, utcnow
from app.utils.text import esc

router = Router(name="plan_links")
router.callback_query.filter(RoleFilter(Role.COACH))


@router.callback_query(F.data.startswith("lnk:"))
async def link_action(cb: CallbackQuery, session: AsyncSession, auth: AuthContext):
    action, coach = cb.data.split(":")[1], await current_coach(session, auth)
    p = await ps.get_for_coach(session, coach.id, arg(cb, 2), fresh=True)
    if p is None:
        await cb.answer("برنامه پیدا نشد.", show_alert=True)
        return
    back = [btn("⬅️ بازگشت به برنامه", f"prg:v:{p.id}:0")]
    sub_ends_at = await subs.active_until(session, coach.id)
    if action == "menu":
        # اگر لینک معتبری از قبل هست، بدون پرسش دوباره همان را نشان بده.
        url = plan_links.current_url(p, sub_ends_at)
        if url:
            state = (f"لینک فعال تا {fmt_date(plan_links.expires_at(p, sub_ends_at), True)}\n{url}")
            rows = [[btn("🔗 نمایش / دریافت لینک", f"lnk:ok:{p.id}")]]
            if p.share_token:
                rows.append([btn("🚫 لغو لینک", f"lnk:off:{p.id}")])
            rows += [[btn("🗑 حذف کامل برنامه", f"lnk:del:{p.id}")], back]
            await show(cb, f"🔗 <b>لینک برنامه</b>\n{state}\n\n{plan_links.RULES}", kb(rows))
            return
        if sub_ends_at is None or as_utc(sub_ends_at) <= utcnow():
            await cb.answer("برای ارسال برنامه، اشتراک را تمدید کنید.", show_alert=True)
            return
        await show(cb, f"📤 <b>ارسال برنامه</b>\nبرنامه‌ی «{esc(p.title)}» برای ورزشکار ارسال شود؟",
                   kb([[btn("✅ ادامه", f"lnk:ok:{p.id}")], [btn("❌ انصراف", f"prg:v:{p.id}:0")]]))
    elif action == "ok":
        if sub_ends_at is None or as_utc(sub_ends_at) <= utcnow():
            await cb.answer("برای ارسال برنامه، اشتراک را تمدید کنید.", show_alert=True)
            return
        try:
            url = plan_links.ensure(p, sub_ends_at)
        except ps.ProgramError as exc:
            await cb.answer(str(exc), show_alert=True)
            return
        await session.commit()
        rows = [
            [InlineKeyboardButton(text="📤 ارسال در تلگرام",
                                  url="https://t.me/share/url?url=" + quote(url, safe=""))],
            [InlineKeyboardButton(text="📋 کپی لینک", copy_text=CopyTextButton(text=url))],
        ]
        if p.share_token:
            rows.append([btn("🚫 لغو لینک", f"lnk:off:{p.id}")])
        rows += [[btn("📋 برنامه‌های من", "prg:m:0:0")], back]
        await show(cb, f"📤 <b>ارسال برنامه</b>\n{url}\n\nفعال تا {fmt_date(plan_links.expires_at(p, sub_ends_at), True)}",
                   kb(rows))
    elif action == "off":
        p.share_token = None
        await show(cb, "لینک لغو شد و دیگر باز نمی‌شود.", kb([back]))
    elif action == "del":
        await show(cb, "برنامه، لینک و گزارش‌های تمرین آن برای همیشه حذف شود؟",
                   kb([[btn("🗑 بله، حذف شود", f"lnk:dely:{p.id}")], back]))
    elif action == "dely":
        await plan_links.delete_plan(session, p)
        await show(cb, "برنامه حذف شد.",
                   kb([[btn("📋 برنامه‌های من", "prg:m:0:0"), btn("🏠 منوی اصلی", "nav:home")]]))


def build_router() -> Router:
    return reusable(router)
