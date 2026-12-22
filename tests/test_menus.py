from aiogram.types import ReplyKeyboardRemove

from app.bot.keyboards.menus import ADMIN_MENU, ATHLETE_MENU, COACH_MENU, menu_for_role
from app.database.models import Role


def _texts(markup):
    return [b.text for row in markup.keyboard for b in row]


def test_menus_match_spec_sizes_and_contents():
    assert len(ADMIN_MENU) == 14 and len(COACH_MENU) == 11 and len(ATHLETE_MENU) == 6
    assert ADMIN_MENU[-1] == "🎟 کدهای تخفیف"
    assert _texts(menu_for_role(Role.COACH)) == COACH_MENU
    assert _texts(menu_for_role(Role.ADMIN)) == ADMIN_MENU
    assert _texts(menu_for_role(Role.ATHLETE)) == ATHLETE_MENU


def test_no_role_gets_no_menu():
    assert isinstance(menu_for_role(None, active=False), ReplyKeyboardRemove)
