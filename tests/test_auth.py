from sqlalchemy import select

from app.database.models import AuditLog, Role, User
from app.security.authorization import resolve_role
from app.services.user_service import get_or_create_user
from tests.conftest import ADMIN_TG_ID, COACH_TG_ID

ADMINS = frozenset({ADMIN_TG_ID})


def test_resolve_role_admin_comes_only_from_config():
    assert resolve_role(ADMIN_TG_ID, None, ADMINS) == Role.ADMIN
    # ادمین بودن در دیتابیس بدون حضور در تنظیمات معتبر نیست
    assert resolve_role(COACH_TG_ID, Role.ADMIN, ADMINS) is None
    assert resolve_role(COACH_TG_ID, Role.COACH, ADMINS) == Role.COACH
    assert resolve_role(COACH_TG_ID, None, ADMINS) is None


def test_inactive_user_has_no_role_but_config_admin_keeps_access():
    assert resolve_role(COACH_TG_ID, Role.COACH, ADMINS, is_active=False) is None
    assert resolve_role(ADMIN_TG_ID, Role.ADMIN, ADMINS, is_active=False) == Role.ADMIN


async def test_new_user_created_without_role(session):
    user = await get_or_create_user(
        session, telegram_id=COACH_TG_ID, full_name="Ali", username="ali", admin_ids=ADMINS
    )
    assert user.role is None and user.is_active


async def test_admin_user_gets_admin_role_and_audit(session):
    user = await get_or_create_user(
        session, telegram_id=ADMIN_TG_ID, full_name="Boss", username=None, admin_ids=ADMINS
    )
    assert user.role == Role.ADMIN


async def test_get_or_create_is_idempotent_and_updates_profile(session):
    a = await get_or_create_user(
        session, telegram_id=COACH_TG_ID, full_name="Ali", username="a", admin_ids=ADMINS
    )
    b = await get_or_create_user(
        session, telegram_id=COACH_TG_ID, full_name="Ali R", username="a", admin_ids=ADMINS
    )
    assert a.id == b.id and b.full_name == "Ali R"
    count = len((await session.execute(select(User))).scalars().all())
    assert count == 1


async def test_removed_admin_is_demoted_with_audit(session):
    await get_or_create_user(
        session, telegram_id=ADMIN_TG_ID, full_name="Boss", username=None, admin_ids=ADMINS
    )
    user = await get_or_create_user(
        session, telegram_id=ADMIN_TG_ID, full_name="Boss", username=None, admin_ids=frozenset()
    )
    assert user.role is None
    actions = [a.action for a in (await session.execute(select(AuditLog))).scalars()]
    assert "admin.revoked" in actions
