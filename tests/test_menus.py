from aiogram.types import ReplyKeyboardRemove

from app.bot.keyboards.menus import ADMIN_MENU, ATHLETE_MENU, COACH_MENU, VISITOR_MENU, back_keyboard, menu_for_role
from app.database.models import Role


def _texts(markup):
    return [b.text for row in markup.keyboard for b in row]


def test_reply_keyboards_are_small_category_menus():
    for menu in (ADMIN_MENU, COACH_MENU, VISITOR_MENU):
        assert 1 <= len(menu) <= 6
    assert len(set(ADMIN_MENU + COACH_MENU + VISITOR_MENU)) >= 14
    assert _texts(menu_for_role(Role.COACH)) == COACH_MENU
    assert _texts(menu_for_role(Role.ADMIN)) == ADMIN_MENU
    assert _texts(menu_for_role(Role.ATHLETE)) == VISITOR_MENU
    assert _texts(menu_for_role(None)) == VISITOR_MENU


def test_no_role_gets_no_menu():
    assert isinstance(menu_for_role(None, active=False), ReplyKeyboardRemove)


def test_reply_keyboard_can_be_hidden_and_reopened():
    # غیرپایدار = کاربر می‌تواند با کنترل تلگرام پنهانش کند؛ one_time = بعد از انتخاب دکمه جمع می‌شود
    # و از دکمه‌ی کیبورد در کادر ورودی دوباره قابل بازشدن است.
    for role in (Role.COACH, Role.ADMIN, Role.ATHLETE, None):
        markup = menu_for_role(role)
        assert markup.is_persistent is False
        assert markup.one_time_keyboard is True
        assert markup.resize_keyboard is True
    back = back_keyboard()
    assert back.is_persistent is False and back.one_time_keyboard is True
    assert _texts(back) == ["🏠 منوی اصلی"]
