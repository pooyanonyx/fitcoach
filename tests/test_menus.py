from aiogram.types import ReplyKeyboardRemove

from app.bot.keyboards.menus import ADMIN_MENU, ATHLETE_MENU, COACH_MENU, VISITOR_MENU, menu_for_role
from app.database.models import Role


def _texts(markup):
    return [b.text for row in markup.keyboard for b in row]


def test_reply_keyboards_are_small_category_menus():
    for menu in (ADMIN_MENU, COACH_MENU, ATHLETE_MENU, VISITOR_MENU):
        assert 1 <= len(menu) <= 6
    assert len(set(ADMIN_MENU + COACH_MENU + ATHLETE_MENU + VISITOR_MENU)) >= 18
    assert _texts(menu_for_role(Role.COACH)) == COACH_MENU
    assert _texts(menu_for_role(Role.ADMIN)) == ADMIN_MENU
    assert _texts(menu_for_role(Role.ATHLETE)) == ATHLETE_MENU
    assert _texts(menu_for_role(None)) == VISITOR_MENU


def test_no_role_gets_no_menu():
    assert isinstance(menu_for_role(None, active=False), ReplyKeyboardRemove)
