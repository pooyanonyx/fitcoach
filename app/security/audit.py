from __future__ import annotations

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import AuditLog

log = logging.getLogger("audit")


async def record_audit(
    session: AsyncSession,
    *,
    action: str,
    actor_user_id: int | None = None,
    actor_telegram_id: int | None = None,
    target_type: str | None = None,
    target_id: str | int | None = None,
    details: dict | None = None,
) -> AuditLog:
    """یک رویداد را در دیتابیس و لاگ ثبت می‌کند (commit را فراخوان‌کننده انجام می‌دهد)."""
    entry = AuditLog(
        action=action,
        actor_user_id=actor_user_id,
        actor_telegram_id=actor_telegram_id,
        target_type=target_type,
        target_id=None if target_id is None else str(target_id),
        details=details,
    )
    session.add(entry)
    await session.flush()
    log.info("audit | action=%s actor=%s target=%s:%s", action, actor_telegram_id, target_type, target_id)
    return entry
