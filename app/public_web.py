"""وب‌سرور داخل پروسه‌ی ربات. مسیرهای عمومی: /p/<token> (لینک برنامه، فقط‌خواندنی) و رسانه/فونت همان صفحه."""
from __future__ import annotations

import asyncio
import ipaddress
import time
import re
from pathlib import Path

from aiohttp import web
from sqlalchemy import select

from app.database.models import Coach, Program, TrainingCycle
from app.services import (
    analytics_service, cycle_page, cycle_service, plan_links, plan_page, program_service as plan_service,
    subscription_service as subs,
)
from app.webapp.api import FONTS, LOGO_FILE, add_routes

PUBLIC_JS_FILE = Path(__file__).with_name("webapp") / "public.js"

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


async def _live_target(session, token: str):
    """Existing plan link or training-cycle link that is valid right now; otherwise 404."""
    p = (await session.execute(select(Program).where(Program.share_token == token))).scalar_one_or_none()
    target = p if p is not None else (await session.execute(
        select(TrainingCycle).where(TrainingCycle.share_token == token))).scalar_one_or_none()
    if target is None or not plan_links.alive(target, await subs.active_until(session, target.coach_id)):
        raise _not_found()
    coach = await session.get(Coach, target.coach_id)
    if coach is None or not coach.user.is_active:
        raise _not_found()
    return ("plan" if p is not None else "cycle"), target


async def _live_plan(session, token: str) -> Program:
    """Backward helper for callers that expect a regular program."""
    kind, target = await _live_target(session, token)
    if kind != "plan":
        raise _not_found()
    return target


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


# هر کاربر: در هر دقیقه حداکثر این تعداد درخواست صفحه/رسانه (ویدئو چند درخواست Range دارد).
PUBLIC_LIMIT, PUBLIC_WINDOW = 240, 60.0


def client_key(request: web.Request) -> str | None:
    """نشانی کاربر؛ پشت پراکسی محلی از آخرین X-Forwarded-For.

    اگر کاربر قابل تشخیص نباشد (پراکسی بدون این سرآیند یا NAT داکر) None: سقف مشترک همه را با هم مسدود می‌کرد.
    """
    def parse(value):
        try:
            return ipaddress.ip_address(value.strip())
        except (ValueError, AttributeError):
            return None

    peer = parse(request.remote)
    if peer is not None and (peer.is_loopback or peer.is_private):
        peer = parse(request.headers.get("X-Forwarded-For", "").split(",")[-1])
        if peer is None or peer.is_loopback or peer.is_private:
            return None
    return str(peer) if peer else None


def rate_limiter(limit: int = PUBLIC_LIMIT, window: float = PUBLIC_WINDOW):
    hits: dict[str, tuple[float, int]] = {}

    def allow(request: web.Request) -> None:
        key, now = client_key(request), time.monotonic()
        if key is None:
            return
        if len(hits) > 10_000:
            for k in [k for k, (start, _) in hits.items() if now - start >= window]:
                del hits[k]
            if len(hits) > 10_000:
                hits.clear()
        start, count = hits.get(key, (now, 0))
        if now - start >= window:
            start, count = now, 0
        if count >= limit:
            raise web.HTTPTooManyRequests(text="درخواست‌ها زیاد است؛ کمی بعد دوباره تلاش کنید.",
                                          headers={**HEADERS, "Retry-After": str(int(window - (now - start)) + 1)})
        hits[key] = (start, count + 1)

    return allow


def create_app(session_factory, storage, bot=None, settings=None) -> web.Application:
    page_limit, media_limit = asyncio.Semaphore(4), asyncio.Semaphore(4)
    allow = rate_limiter()

    async def plan(request: web.Request) -> web.Response:
        allow(request)
        token = request.match_info["token"]
        async with page_limit, session_factory() as session:
            kind, target = await _live_target(session, token)
            if kind == "cycle":
                body = await cycle_page.render(session, storage, target, token, request.query, bot)
            else:
                body = await plan_page.render(session, storage, target, token, bot)
            if request.method == "GET" and is_human_visit(request):
                plan_links.touch(target)
                if kind == "plan":
                    await analytics_service.record_plan_visit(session, target)
                else:
                    await cycle_service.touch_references(session, target)
                await session.commit()
        return web.Response(text=body, content_type="text/html", charset="utf-8", headers=HEADERS)

    async def media(request: web.Request) -> web.Response:
        allow(request)
        index = int(request.match_info["n"])
        async with session_factory() as session:
            kind, target = await _live_target(session, request.match_info["token"])
            if kind == "cycle":
                cycle_rows = await cycle_service.public_programs(session, target)
                items = [it for _, program, _ in cycle_rows if program is not None
                         for _, _, rows in plan_service.sessions(program) for it in rows]
            else:
                items = [it for _, _, rows in plan_service.sessions(target) for it in rows]
            exercise = items[index - 1].exercise if 1 <= index <= len(items) else None
        # بیرون از نشست دیتابیس: دانلود کند نباید اتصال‌ها را نگه دارد.
        async with media_limit:
            found = await plan_page.load_media(exercise, storage, bot) if exercise else None
        if found is None:
            raise _not_found()
        return _bytes_response(request, found)

    async def brand_logo(request: web.Request) -> web.Response:
        """Official FitCoach logo for a live public link (same asset as the Mini App)."""
        allow(request)
        async with session_factory() as session:
            await _live_target(session, request.match_info["token"])
        return web.FileResponse(LOGO_FILE, headers={
            "Cache-Control": "public, max-age=86400", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer"})

    async def public_js(_request: web.Request) -> web.Response:
        res = web.Response(text=PUBLIC_JS_FILE.read_text("utf-8"), content_type="application/javascript",
                           headers={**HEADERS, "Cache-Control": "public, max-age=3600"})
        res.enable_compression()
        return res

    async def font(request: web.Request) -> web.FileResponse:
        return web.FileResponse(FONTS / request.match_info["name"], headers={
            "Cache-Control": "public, max-age=2592000, immutable", "X-Content-Type-Options": "nosniff"})

    app = web.Application(client_max_size=22 * 1024 * 1024)
    if bot is not None and settings is not None:
        add_routes(app, session_factory, storage, bot, settings)
    app.router.add_get(r"/p/{token:[A-Za-z0-9_-]{32}}", plan)
    app.router.add_get(r"/p/{token:[A-Za-z0-9_-]{32}}/m/{n:\d{1,4}}", media)
    app.router.add_get(r"/p/{token:[A-Za-z0-9_-]{32}}/logo", brand_logo)
    app.router.add_get(r"/p/{token:[A-Za-z0-9_-]{32}}/brand/logo", brand_logo)  # legacy URL
    app.router.add_get("/p/public.js", public_js)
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
