"""وب‌سرور داخل پروسه‌ی ربات. مسیرهای عمومی: /p/<token> (لینک برنامه، فقط‌خواندنی) و رسانه/فونت همان صفحه."""
from __future__ import annotations

import asyncio
import re

from aiohttp import web
from sqlalchemy import select

from app.database.models import Coach, Program
from app.services import plan_links, plan_page, program_service as plan_service, subscription_service as subs
from app.webapp.api import FONTS, add_routes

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


def _not_found() -> web.HTTPNotFound:
    return web.HTTPNotFound(text="این لینک در دسترس نیست.", headers=HEADERS)


async def _live_plan(session, token: str) -> Program:
    """برنامه‌ای که لینکش همین حالا معتبر است؛ وگرنه 404 (بدون فاش‌کردن دلیل)."""
    p = (await session.execute(select(Program).where(Program.share_token == token))).scalar_one_or_none()
    if p is None or not plan_links.alive(p, await subs.active_until(session, p.coach_id)):
        raise _not_found()
    coach = await session.get(Coach, p.coach_id)
    if not coach.user.is_active:
        raise _not_found()
    return p


def _bytes_response(request: web.Request, media: plan_page.Media) -> web.Response:
    """پاسخ رسانه با پشتیبانی Range (سافاری برای ویدئو لازم دارد)."""
    data, headers, status = media.data, {**HEADERS, "Accept-Ranges": "bytes"}, 200
    try:
        rng = request.http_range
    except ValueError:
        raise web.HTTPRequestRangeNotSatisfiable(headers=HEADERS) from None
    if rng.start is not None or rng.stop is not None:
        start, stop, _ = rng.indices(len(data))
        if start >= stop:
            raise web.HTTPRequestRangeNotSatisfiable(headers=HEADERS)
        headers["Content-Range"] = f"bytes {start}-{stop - 1}/{len(data)}"
        data, status = data[start:stop], 206
    return web.Response(body=data, status=status, content_type=plan_page.MIME[media.kind], headers=headers)


def create_app(session_factory, storage, bot=None, settings=None) -> web.Application:
    page_limit, media_limit = asyncio.Semaphore(4), asyncio.Semaphore(4)

    async def plan(request: web.Request) -> web.Response:
        token = request.match_info["token"]
        async with page_limit, session_factory() as session:
            p = await _live_plan(session, token)
            body = await plan_page.render(session, storage, p, token, bot)
            if request.method == "GET" and is_human_visit(request):
                plan_links.touch(p)
                await session.commit()
        return web.Response(text=body, content_type="text/html", charset="utf-8", headers=HEADERS)

    async def media(request: web.Request) -> web.Response:
        index = int(request.match_info["n"])
        async with session_factory() as session:
            p = await _live_plan(session, request.match_info["token"])
            items = [it for _, _, rows in plan_service.sessions(p) for it in rows]
            exercise = items[index - 1].exercise if 1 <= index <= len(items) else None
        # بیرون از نشست دیتابیس: دانلود کند نباید اتصال‌ها را نگه دارد.
        async with media_limit:
            found = await plan_page.load_media(exercise, storage, bot) if exercise else None
        if found is None:
            raise _not_found()
        return _bytes_response(request, found)

    async def font(request: web.Request) -> web.FileResponse:
        return web.FileResponse(FONTS / request.match_info["name"], headers={
            "Cache-Control": "public, max-age=2592000, immutable", "X-Content-Type-Options": "nosniff"})

    app = web.Application(client_max_size=22 * 1024 * 1024)
    if bot is not None and settings is not None:
        add_routes(app, session_factory, storage, bot, settings)
    app.router.add_get(r"/p/{token:[A-Za-z0-9_-]{32}}", plan)
    app.router.add_get(r"/p/{token:[A-Za-z0-9_-]{32}}/m/{n:\d{1,4}}", media)
    app.router.add_get(r"/p/fonts/{name:Vazirmatn-(?:Regular|Bold)\.ttf}", font)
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
