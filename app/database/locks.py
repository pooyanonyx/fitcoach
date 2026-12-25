"""Row locks that serialise "read, decide, write" sequences for one coach or user.

PostgreSQL takes a row lock (FOR NO KEY UPDATE, so foreign-key inserts are not blocked). SQLite has no
row locks, so a no-op UPDATE takes its single write lock instead. Both are held until commit/rollback.
Call this *before* reading the values the decision depends on.
"""
from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Coach, User


async def _lock(session: AsyncSession, model, ids: tuple[int, ...]) -> None:
    for row_id in sorted(set(ids)):   # fixed order: two transactions can never deadlock on these
        if session.get_bind().dialect.name == "sqlite":
            # Plain SQL on purpose: an ORM update() would also fire onupdate column defaults.
            await session.execute(text(f"UPDATE {model.__tablename__} SET id = id WHERE id = :id"), {"id": row_id})
        else:
            await session.execute(select(model.id).where(model.id == row_id).with_for_update(key_share=True))


async def lock_coaches(session: AsyncSession, *coach_ids: int) -> None:
    await _lock(session, Coach, coach_ids)


async def lock_user(session: AsyncSession, user_id: int) -> None:
    await _lock(session, User, (user_id,))
