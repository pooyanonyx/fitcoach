"""تست یکپارچه: آپدیت واقعی تلگرام از طریق Dispatcher، با شبکه‌ی جعلی."""
from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from aiogram.types import CallbackQuery, Chat, InlineKeyboardButton, Message, Update
from aiogram.types import User as TgUser

from app.bot.keyboards.menus import ADMIN_MENU, COACH_MENU
from app.bot.setup import create_bot, create_dispatcher
from app.database.models import Athlete, Coach, Role, User
from app.bot.keyboards.menus import A_STATS, C_HELP
from app.handlers.coach.dashboard import HELP as COACH_HELP
from app.handlers.common import INACTIVE, NOT_ACTIVATED, UNKNOWN_MESSAGE
from tests.conftest import (
    ADMIN_TG_ID, ATHLETE_TG_ID, COACH_TG_ID, STRANGER_TG_ID,
    FakeTelegramSession, make_settings,
)


@pytest.fixture
def fake():
    return FakeTelegramSession()


@pytest.fixture
def dp_and_bot(session_factory, fake):
    settings = make_settings()
    return create_dispatcher(settings, session_factory), create_bot(settings, session=fake)


async def send(dp, bot, tg_id, text, chat_type="private", update_id=1):
    msg = Message(
        message_id=update_id,
        date=datetime.now(timezone.utc),
        chat=Chat(id=tg_id, type=chat_type),
        from_user=TgUser(id=tg_id, is_bot=False, first_name="T"),
        text=text,
    )
    await dp.feed_update(bot, Update(update_id=update_id, message=msg))


async def tap(dp, bot, tg_id, data, update_id=1):
    msg = Message(
        message_id=update_id,
        date=datetime.now(timezone.utc),
        chat=Chat(id=tg_id, type="private"),
        from_user=TgUser(id=999, is_bot=True, first_name="FitCoach"),
        text="menu",
    )
    cb = CallbackQuery(
        id=f"cb{update_id}",
        from_user=TgUser(id=tg_id, is_bot=False, first_name="T"),
        chat_instance="ci",
        message=msg,
        data=data,
    )
    await dp.feed_update(bot, Update(update_id=update_id, callback_query=cb))


async def seed(session_factory, telegram_id, role, active=True):
    async with session_factory() as s:
        user = User(telegram_id=telegram_id, role=role, is_active=active)
        s.add(user)
        await s.flush()
        if role == Role.COACH:
            s.add(Coach(user_id=user.id))
        elif role == Role.ATHLETE:
            s.add(Athlete(user_id=user.id))
        await s.commit()


async def test_stranger_start_gets_not_activated(dp_and_bot, fake):
    dp, bot = dp_and_bot
    await send(dp, bot, STRANGER_TG_ID, "/start")
    assert any(m.text == NOT_ACTIVATED for m in fake.sent)
    assert fake.sent[-1].reply_markup is not None   # inline main menu for the role


async def test_admin_start_gets_admin_menu_and_menu_item_works(dp_and_bot, fake):
    dp, bot = dp_and_bot
    await send(dp, bot, ADMIN_TG_ID, "/start")
    assert any("ادمین" in m.text for m in fake.sent)
    assert fake.sent[-1].reply_markup is not None
    await send(dp, bot, ADMIN_TG_ID, A_STATS, update_id=2)
    assert fake.sent[-1].text.startswith("<b>آمار سیستم</b>")


async def test_stranger_cannot_trigger_admin_menu_by_typing_button_text(dp_and_bot, fake):
    dp, bot = dp_and_bot
    await send(dp, bot, STRANGER_TG_ID, A_STATS)
    # متن دکمه‌ی ادمین برای کاربر فعال‌نشده فقط راهنمای فعال‌سازی است؛ هیچ داده‌ای نمی‌دهد
    assert any(m.text == NOT_ACTIVATED for m in fake.sent) and "آمار" not in fake.sent[-2].text
    assert fake.sent[-1].reply_markup is not None


async def test_coach_cannot_use_admin_menu(dp_and_bot, fake, session_factory):
    dp, bot = dp_and_bot
    await seed(session_factory, COACH_TG_ID, Role.COACH)
    await send(dp, bot, COACH_TG_ID, ADMIN_MENU[0])
    assert any(m.text == UNKNOWN_MESSAGE for m in fake.sent)
    await send(dp, bot, COACH_TG_ID, C_HELP, update_id=2)
    assert fake.sent[-1].text == COACH_HELP


async def test_athlete_cannot_use_coach_menu(dp_and_bot, fake, session_factory):
    dp, bot = dp_and_bot
    await seed(session_factory, ATHLETE_TG_ID, Role.ATHLETE)
    await send(dp, bot, ATHLETE_TG_ID, COACH_MENU[0])
    assert any(m.text == UNKNOWN_MESSAGE for m in fake.sent)


async def test_db_admin_role_without_config_is_not_admin(dp_and_bot, fake, session_factory):
    dp, bot = dp_and_bot
    await seed(session_factory, 5005, Role.ADMIN)  # در ADMIN_IDS نیست
    await send(dp, bot, 5005, A_STATS)
    assert "آمار" not in fake.sent[-1].text


async def test_inactive_coach_is_blocked(dp_and_bot, fake, session_factory):
    dp, bot = dp_and_bot
    await seed(session_factory, COACH_TG_ID, Role.COACH, active=False)
    await send(dp, bot, COACH_TG_ID, COACH_MENU[0])
    assert fake.sent[-1].text == INACTIVE


async def test_group_messages_are_ignored(dp_and_bot, fake):
    dp, bot = dp_and_bot
    await send(dp, bot, ADMIN_TG_ID, "/start", chat_type="group")
    assert fake.sent == []


async def test_stranger_referral_deeplink_and_menu_flow(dp_and_bot, fake, session_factory):
    from app.database.models import Referral
    from app.services import referral_service as refs
    dp, bot = dp_and_bot
    await seed(session_factory, COACH_TG_ID, Role.COACH)
    async with session_factory() as s:
        coach = (await s.execute(select(Coach))).scalar_one()
        code = await refs.get_or_create_code(s, coach)
        await s.commit()
    await send(dp, bot, STRANGER_TG_ID, f"/start ref_{code}")
    texts = [m.text for m in fake.sent]
    # لینک معرف فقط راهنماست؛ هیچ رکورد/پاداشی از ورود یا ثبت کد ساخته نمی‌شود
    assert any("هنگام خرید" in t and "تأیید پرداخت" in t for t in texts)
    assert any(t == NOT_ACTIVATED for t in texts)
    async with session_factory() as s:
        assert (await s.execute(select(Referral))).scalars().all() == []

    # دکمه‌ی «🎁 کد معرف» فقط راهنمای واردکردن کد در تسویه‌ی خرید است
    from app.bot.keyboards.menus import V_REF
    await send(dp, bot, 6006, V_REF, update_id=2)
    assert "هنگام خرید" in fake.sent[-1].text
    await send(dp, bot, 6006, code, update_id=3)
    async with session_factory() as s:
        assert (await s.execute(select(Referral))).scalars().all() == []


async def test_coach_wallet_menu_and_admin_finance_menu(dp_and_bot, fake, session_factory):
    from app.bot.keyboards.menus import A_FINANCE, C_WALLET
    dp, bot = dp_and_bot
    await seed(session_factory, COACH_TG_ID, Role.COACH)
    await send(dp, bot, COACH_TG_ID, C_WALLET)
    assert "کیف پول و معرفی" in fake.sent[-1].text and "موجودی" in fake.sent[-1].text
    await send(dp, bot, ADMIN_TG_ID, A_FINANCE, update_id=2)
    assert "امور مالی" in fake.sent[-1].text and "کیف پول مربیان" in fake.sent[-1].text


async def test_user_row_is_persisted_after_start(dp_and_bot, session_factory):
    dp, bot = dp_and_bot
    await send(dp, bot, STRANGER_TG_ID, "/start")
    async with session_factory() as s:
        from sqlalchemy import select
        users = (await s.execute(select(User))).scalars().all()
    assert [u.telegram_id for u in users] == [STRANGER_TG_ID]


async def test_coach_account_button_opens_without_validation_error(dp_and_bot, fake, session_factory):
    dp, bot = dp_and_bot
    await seed(session_factory, COACH_TG_ID, Role.COACH)
    await tap(dp, bot, COACH_TG_ID, "acc:show")
    last = fake.sent[-1]
    assert "حساب کاربری" in last.text
    rows = last.reply_markup.inline_keyboard
    assert [b.text for b in rows[0]] == ["⬅️ بازگشت", "🏠 منوی اصلی"]
    assert all("نام نمایشی" not in b.text for row in rows for b in row)
    assert all(isinstance(b, InlineKeyboardButton) for row in rows for b in row)


@pytest.mark.parametrize("role,tg_id", [(Role.ADMIN, ADMIN_TG_ID), (Role.COACH, COACH_TG_ID), (Role.ATHLETE, ATHLETE_TG_ID)])
async def test_every_menu_button_responds_without_error(dp_and_bot, fake, session_factory, role, tg_id):
    """هر دکمه‌ی منو باید بدون خطای داخلی جواب بدهد (تزریق وابستگی‌ها و امضای هندلرها درست است)."""
    from app.bot.keyboards.menus import MENUS
    from app.bot.setup import SAFE_ERROR_TEXT
    dp, bot = dp_and_bot
    if role != Role.ADMIN:
        await seed(session_factory, tg_id, role)
    from app.bot.middlewares.throttle import ThrottleMiddleware
    throttle = next(m for m in dp.message.outer_middleware if isinstance(m, ThrottleMiddleware))
    for i, text in enumerate(MENUS[role], 1):
        throttle.hits[tg_id].clear()
        before = len(fake.sent)
        await send(dp, bot, tg_id, text, update_id=i)
        assert len(fake.sent) > before, text
        assert fake.sent[-1].text != SAFE_ERROR_TEXT, text
