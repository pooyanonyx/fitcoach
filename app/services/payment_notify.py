from __future__ import annotations

import logging

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

from app.database.models import Invoice
from app.handlers.helpers import btn, kb
from app.services.subscription_service import PLAN_LABEL
from app.utils.dates import fmt_date
from app.utils.text import esc, format_card, money

log = logging.getLogger(__name__)


def review_caption(inv: Invoice, duplicate: Invoice | None = None) -> str:
    u = inv.coach.user
    warn = (f"⚠️ <b>هشدار:</b> همین تصویر رسید قبلاً برای فاکتور #{duplicate.id} هم ثبت شده است!\n\n"
            if duplicate else "")
    sim = "🧪 <b>فاکتور شبیه‌سازی (توسعه)</b>\n" if inv.is_simulated else ""
    label = inv.product.title if inv.product_id and inv.product is not None else PLAN_LABEL[inv.plan]
    money_line = (f"مبلغ کل: {money(inv.original_amount or inv.amount)} | از کیف پول: {money(inv.wallet_used)}\n"
                  f"قابل پرداخت: <b>{money(inv.amount)}</b> تومان" if inv.wallet_used
                  else f"مبلغ: <b>{money(inv.amount)}</b> تومان")
    return (f"🧾 <b>رسید پرداخت</b>\n{sim}{warn}"
            f"فاکتور: #{inv.id}\nخریدار: {esc(u.full_name)} (@{esc(u.username or '-')})\n"
            f"شناسه: <code>{u.telegram_id}</code>\nطرح: {esc(label)}\n"
            f"{money_line}\nکارت مقصد: <code>{format_card(inv.card_number) or '—'}</code>\n"
            f"زمان ارسال: {fmt_date(inv.receipt_sent_at, True)}"
            + (f"\n\n📝 رسید متنی:\n{esc(inv.receipt_text[:500])}" if inv.receipt_text else ""))


def review_keyboard(invoice_id: int):
    return kb([[btn("✅ تأیید", f"adm:pa:{invoice_id}"), btn("❌ رد", f"adm:pr:{invoice_id}")],
               [btn("💬 پیام به خریدار", f"adm:pm:{invoice_id}")]])


async def send_review(bot: Bot, chat_id: int, inv: Invoice, duplicate: Invoice | None = None) -> bool:
    cap, markup = review_caption(inv, duplicate), review_keyboard(inv.id)
    try:
        if inv.receipt_file_id:
            await bot.send_photo(chat_id, inv.receipt_file_id, caption=cap, reply_markup=markup)
        else:
            missing = ("\n(تصویر رسید را در پنل مدیریت ببینید)" if inv.receipt_path
                       else "" if inv.receipt_text else "\n(رسید تصویری ندارد)")
            await bot.send_message(chat_id, cap + missing, reply_markup=markup)
        return True
    except TelegramAPIError as first_error:
        if not inv.receipt_file_id:   # چیزی برای ارسال دوباره به‌صورت سند نیست
            log.warning("ارسال رسید به ادمین ناموفق | admin=%s | %s", chat_id, first_error)
            return False
        try:  # شاید فایل سند باشد نه عکس
            await bot.send_document(chat_id, inv.receipt_file_id, caption=cap, reply_markup=markup)
            return True
        except TelegramAPIError as exc:
            log.warning("ارسال رسید به ادمین ناموفق | admin=%s | %s", chat_id, exc)
            return False
