"""تیکت پشتیبانی: هر کاربر یک تیکت باز؛ همه‌ی پیام‌ها در همان تیکت می‌مانند."""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.locks import lock_user
from app.database.models import Ticket, TicketMessage
from app.utils.dates import utcnow

MAX_TEXT = 2000


async def open_ticket(session: AsyncSession, user_id: int) -> Ticket | None:
    return (await session.execute(select(Ticket).where(
        Ticket.user_id == user_id, Ticket.status == "OPEN"))).scalar_one_or_none()


async def get_or_open(session: AsyncSession, user_id: int) -> Ticket:
    await lock_user(session, user_id)   # parallel messages share one ticket
    ticket = await open_ticket(session, user_id)
    if ticket is None:
        ticket = Ticket(user_id=user_id)
        session.add(ticket)
        await session.flush()
    return ticket


async def add_message(session: AsyncSession, ticket: Ticket, sender_user_id: int, text: str,
                      *, from_admin: bool = False, photo_file_id: str | None = None) -> None:
    session.add(TicketMessage(ticket_id=ticket.id, sender_user_id=sender_user_id, from_admin=from_admin,
                              text=(text or "")[:MAX_TEXT], photo_file_id=photo_file_id))
    await session.flush()


async def history(session: AsyncSession, ticket_id: int, limit: int = 10) -> list[TicketMessage]:
    rows = (await session.execute(select(TicketMessage).where(TicketMessage.ticket_id == ticket_id)
                                  .order_by(TicketMessage.id.desc()).limit(limit))).scalars().all()
    return list(reversed(rows))


async def close(session: AsyncSession, ticket: Ticket, admin_user_id: int) -> bool:
    if ticket.status != "OPEN":
        return False
    ticket.status, ticket.closed_at, ticket.closed_by_user_id = "CLOSED", utcnow(), admin_user_id
    await session.flush()
    return True


async def open_list(session: AsyncSession) -> list[Ticket]:
    return list((await session.execute(select(Ticket).where(Ticket.status == "OPEN")
                                       .order_by(Ticket.id))).scalars().all())
