"""رویدادهای معنادار حساب مربی و ادمین."""
from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ActivityEvent


async def record(session: AsyncSession, *, actor_user_id: int | None = None,
                 target_coach_id: int | None = None, event_type: str,
                 entity_type: str | None = None, entity_id: str | None = None,
                 summary: str = "", old_value=None, new_value=None) -> ActivityEvent:
    ev = ActivityEvent(
        actor_user_id=actor_user_id,
        target_coach_id=target_coach_id,
        event_type=event_type,
        entity_type=entity_type,
        entity_id=entity_id,
        summary=summary[:300],
        old_value=old_value,
        new_value=new_value,
    )
    session.add(ev)
    await session.flush()
    return ev


async def list_for_coach(session: AsyncSession, coach_id: int, *, event_types=None, limit: int = 50, offset: int = 0):
    from sqlalchemy import select
    q = select(ActivityEvent).where(ActivityEvent.target_coach_id == coach_id)
    if event_types:
        q = q.where(ActivityEvent.event_type.in_(event_types))
    q = q.order_by(ActivityEvent.id.desc()).offset(offset).limit(limit)
    return list((await session.execute(q)).scalars().all())


async def list_admin(session: AsyncSession, *, event_types=None, limit: int = 100, offset: int = 0):
    from sqlalchemy import select
    q = select(ActivityEvent)
    if event_types:
        q = q.where(ActivityEvent.event_type.in_(event_types))
    q = q.order_by(ActivityEvent.id.desc()).offset(offset).limit(limit)
    return list((await session.execute(q)).scalars().all())