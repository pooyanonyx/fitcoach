import os
from datetime import datetime, timezone

import pytest_asyncio
from aiogram.client.session.base import BaseSession
from aiogram.methods import GetFile, GetMe, SendMessage, SendPhoto
from aiogram.methods import AnswerCallbackQuery, EditMessageReplyMarkup, EditMessageText
from aiogram.types import Chat, File, Message, PhotoSize, User as TgUser

from app.config import Settings
from app.database.base import Base
from app.database.connection import create_engine, create_session_factory
import app.database.models  # noqa: F401

FAKE_TOKEN = "123456789:AAExampleTokenForTestsOnly_abcdefghijklmnop"
TINY_JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
ADMIN_TG_ID = 1001
COACH_TG_ID = 2002
ATHLETE_TG_ID = 3003
STRANGER_TG_ID = 4004


def make_settings(**overrides) -> Settings:
    values = dict(BOT_TOKEN=FAKE_TOKEN, ADMIN_IDS=str(ADMIN_TG_ID), APP_ENV="test")
    values.update(overrides)
    return Settings(_env_file=None, **values)


@pytest_asyncio.fixture
async def engine():
    # TEST_DATABASE_URL=postgresql+asyncpg://... runs the suite on PostgreSQL (use a disposable database:
    # its tables are dropped before every test).
    url = os.environ.get("TEST_DATABASE_URL") or "sqlite+aiosqlite:///:memory:"
    eng = create_engine(url)
    async with eng.begin() as conn:
        if ":memory:" not in url:
            await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def session_factory(engine):
    return create_session_factory(engine)


@pytest_asyncio.fixture(autouse=True)
async def seed_payment_defaults(session_factory):
    """Seed mutable payment settings and products that used to come from .env in tests."""
    from sqlalchemy import select
    from app.database.models import Product
    from app.services import payment_service as pay, settings_service as cfg
    async with session_factory() as s:
        await cfg.set_value(s, "card_number", "6037997000000000")
        await cfg.set_value(s, "card_owner", "Test")
        await pay.ensure_default_products(s)
        for code, price in (("sub_monthly", 1_000_000), ("sub_yearly", 2_000_000)):
            p = (await s.execute(select(Product).where(Product.code == code))).scalar_one()
            p.price = price
        await s.commit()


@pytest_asyncio.fixture
async def session(session_factory):
    async with session_factory() as s:
        yield s


class FakeTelegramSession(BaseSession):
    """جایگزین شبکه: درخواست‌های ارسالی ربات را ثبت می‌کند، بدون اتصال واقعی."""

    def __init__(self) -> None:
        super().__init__()
        self.sent: list[SendMessage] = []

    async def close(self) -> None:
        return None

    async def make_request(self, bot, method, timeout=None):
        if isinstance(method, SendMessage):
            self.sent.append(method)
            return Message(
                message_id=len(self.sent),
                date=datetime.now(timezone.utc),
                chat=Chat(id=method.chat_id, type="private"),
                text=method.text,
            )
        if isinstance(method, SendPhoto):
            self.sent.append(method)
            return Message(
                message_id=len(self.sent),
                date=datetime.now(timezone.utc),
                chat=Chat(id=method.chat_id, type="private"),
                caption=method.caption,
                photo=[PhotoSize(file_id="test_photo_file_id", file_unique_id="uniq", width=1, height=1)],
            )
        if isinstance(method, GetFile):
            return File(file_id=method.file_id, file_unique_id="uniq", file_size=len(TINY_JPEG),
                        file_path="photos/test.jpg")
        if isinstance(method, EditMessageText):
            self.sent.append(method)
            return Message(
                message_id=1,
                date=datetime.now(timezone.utc),
                chat=Chat(id=getattr(method, "chat_id", None) or 0, type="private"),
                text=method.text or "edited",
            )
        if isinstance(method, EditMessageReplyMarkup):
            return Message(
                message_id=1,
                date=datetime.now(timezone.utc),
                chat=Chat(id=getattr(method, "chat_id", None) or 0, type="private"),
                text=getattr(method, "text", None) or "edited",
            )
        if isinstance(method, AnswerCallbackQuery):
            return True
        if isinstance(method, GetMe):
            return TgUser(id=999, is_bot=True, first_name="FitCoach", username="fitcoach_test_bot")
        raise NotImplementedError(type(method).__name__)

    async def stream_content(self, *args, **kwargs):
        yield TINY_JPEG
