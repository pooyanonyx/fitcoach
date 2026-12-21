from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Role, User
from app.security.audit import record_audit


async def _get_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    return (
        await session.execute(select(User).where(User.telegram_id == telegram_id))
    ).scalar_one_or_none()


async def get_or_create_user(
    session: AsyncSession,
    *,
    telegram_id: int,
    full_name: str | None,
    username: str | None,
    admin_ids: frozenset[int],
) -> User:
    """کاربر را از روی شناسه‌ی تأییدشده‌ی تلگرام پیدا یا ایجاد می‌کند.

    شناسه فقط از context رسمی تلگرام می‌آید، هرگز از متن پیام کاربر.
    """
    full_name = full_name[:200] if full_name else None
    username = username[:64] if username else None

    user = await _get_by_telegram_id(session, telegram_id)
    if user is None:
        user = User(
            telegram_id=telegram_id,
            role=Role.ADMIN if telegram_id in admin_ids else None,
            full_name=full_name,
            username=username,
        )
        session.add(user)
        try:
            await session.flush()
        except IntegrityError:
            # دو درخواست هم‌زمان از یک کاربر جدید؛ دیگری زودتر ساخته است.
            await session.rollback()
            user = await _get_by_telegram_id(session, telegram_id)
            if user is None:
                raise
        else:
            return user

    if user.full_name != full_name:
        user.full_name = full_name
    if user.username != username:
        user.username = username

    # همگام‌سازی نقش ادمین با تنظیمات امن
    if telegram_id in admin_ids and user.role != Role.ADMIN:
        user.role = Role.ADMIN
        await record_audit(
            session, action="admin.granted", actor_user_id=user.id,
            actor_telegram_id=telegram_id, target_type="user", target_id=user.id,
        )
    elif telegram_id not in admin_ids and user.role == Role.ADMIN:
        user.role = None
        await record_audit(
            session, action="admin.revoked", actor_user_id=user.id,
            actor_telegram_id=telegram_id, target_type="user", target_id=user.id,
        )
    await session.flush()
    return user
