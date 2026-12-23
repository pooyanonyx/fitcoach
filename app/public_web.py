"""وب‌سرور داخل پروسه‌ی ربات. تنها مسیر عمومی: /p/<token> (لینک برنامه، فقط‌خواندنی)."""
from __future__ import annotations

import asyncio
import re

from aiohttp import web
from sqlalchemy import select

from app.database.models import Program
from app.services import html_export, plan_links, subscription_service as subs
from app.webapp.api import add_routes

HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex",
           "X-Content-Type-Options": "nosniff", "Server": "web"}
ROBOT = re.compile(r"bot|crawl|spider|preview|facebookexternalhit|whatsapp", re.I)
PREFETCH_HEADERS = ("Purpose", "Sec-Purpose", "X-Purpose", "X-Moz")
PREFETCH_WORDS = ("prefetch", "preview", "prerender")


def is_human_visit(request: web.Request) -> bool:
    """فقط بازدید واقعی انسان شمرده می‌شود؛ ربات‌ها، پیش‌نمایش‌ها و درخواست‌های خودکار نه."""
    ua = request.headers.get("User-Agent", "")
    if not ua or ROBOT.search(ua):
        return False
    purpose = " ".join(request.headers.get(h, "") for h in PREFETCH_HEADERS).lower()
    return not any(word in purpose for word in PREFETCH_WORDS)


def create_app(session_factory, storage, bot=None, settings=None) -> web.Application:
    limit = asyncio.Semaphore(2)   # صفحه رسانه‌ها را در خود دارد؛ مصرف حافظه محدود بماند

    async def plan(request: web.Request) -> web.Response:
        async with limit, session_factory() as session:
            p = (await session.execute(select(Program).where(
                Program.share_token == request.match_info["token"]))).scalar_one_or_none()
            if p is None:
                raise web.HTTPNotFound(text="این لینک در دسترس نیست.", headers=HEADERS)
            sub_ends_at = await subs.active_until(session, p.coach_id)
            if not plan_links.alive(p, sub_ends_at):
                raise web.HTTPNotFound(text="این لینک در دسترس نیست.", headers=HEADERS)
            body = (await html_export.build_html(session, storage, p, bot)).content
            if request.method == "GET" and is_human_visit(request):
                plan_links.touch(p)
                await session.commit()
        return web.Response(body=body, content_type="text/html", charset="utf-8", headers=HEADERS)

    app = web.Application(client_max_size=22 * 1024 * 1024)
    if bot is not None and settings is not None:
        add_routes(app, session_factory, storage, bot, settings)
    app.router.add_get(r"/p/{token:[A-Za-z0-9_-]{32}}", plan)
    return app


async def start(public_url: str, port: int, session_factory, storage, bot=None, settings=None) -> web.AppRunner:
    runner = web.AppRunner(create_app(session_factory, storage, bot, settings), access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", port).start()
    except OSError:
        await runner.cleanup()
        raise
    plan_links.base_url = public_url
    return runner


async def stop(runner: web.AppRunner) -> None:
    plan_links.base_url = ""
    await runner.cleanup()
