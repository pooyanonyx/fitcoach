"""وب‌سرور کوچک و فقط‌خواندنی برای لینک عمومی GIF. داخل همان پروسه‌ی ربات اجرا می‌شود.

فقط دو مسیر دارد: ``/g/<token>`` (صفحه) و ``/g/<token>/media`` (فایل همان حرکت).
مسیر فایل فقط از دیتابیس می‌آید، نه از درخواست، و باید داخل پوشه‌ی GIFها باشد
(رسیدهای پرداخت و لاگ‌ها هم در storage هستند).
"""
from __future__ import annotations

import asyncio
import io
import logging
import re
from html import escape

from aiogram import Bot
from aiohttp import web
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.database.models import Exercise
from app.services import exercise_service as es, gif, library_service, public_links
from app.services.storage import LocalStorage

log = logging.getLogger(__name__)

TOKEN = r"{token:[A-Za-z0-9_-]{22}}"
CONTENT_TYPE = {"gif": "image/gif", "mp4": "video/mp4"}
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow",
    "Content-Security-Policy": "default-src 'none'; img-src 'self'; media-src 'self'; style-src 'unsafe-inline'; "
                               "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
    "Cache-Control": "no-cache",   # مرورگر هر بار می‌پرسد: GIF تازه نشان داده شود و حرکت غیرفعال باز نشود
    "Server": "web",
}
PAGE = """<!doctype html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title><meta property="og:title" content="{title}">
<style>:root{{color-scheme:light dark}}body{{margin:0;padding:16px;font-family:Tahoma,sans-serif;text-align:center}}
h1{{font-size:1.25rem}}img,video{{max-width:100%;width:480px;height:auto;background:#fff;border-radius:12px}}</style>
</head><body>{body}</body></html>"""


def _file_kind(storage: LocalStorage, rel: str | None) -> str | None:
    """نوع فایل محلی، فقط اگر داخل پوشه‌ی GIFها و سالم باشد؛ وگرنه None."""
    if not rel:
        return None
    try:
        path = storage.resolve(rel)
        if storage.resolve(es.FOLDER["gif"]) not in path.parents or not path.is_file():
            return None
        raw = path.read_bytes()
    except (OSError, ValueError):
        return None
    kind = es.detect_file_type(raw)
    if kind == "gif" and gif.inspect(raw) is None:
        return None
    return kind if kind in CONTENT_TYPE else None


def create_app(session_factory: async_sessionmaker[AsyncSession], storage: LocalStorage,
               bot: Bot | None = None, fetch: library_service.Fetch = library_service.http_fetch) -> web.Application:
    locks: dict[int, asyncio.Lock] = {}

    async def lookup(token: str) -> Exercise:
        async with session_factory() as session:
            ex = await public_links.find(session, token)
        if ex is None:
            raise web.HTTPNotFound()
        return ex

    async def download(ex: Exercise) -> bytes | None:
        try:
            if ex.gif_source_url:
                return await fetch(ex.gif_source_url)
            if ex.gif_file_id and bot:   # رکورد قدیمی که فقط file_id دارد؛ توکن ربات سمت سرور می‌ماند
                buf = io.BytesIO()
                await bot.download(ex.gif_file_id, destination=buf)
                return buf.getvalue()
        except Exception as exc:  # noqa: BLE001
            log.warning("دریافت GIF برای لینک عمومی ناموفق بود | ex=%s | %s", ex.id, type(exc).__name__)
        return None

    async def local_media(token: str) -> tuple[Exercise, str]:
        """فایل محلی حرکت؛ اگر هنوز ذخیره نشده، یک بار دانلود و ذخیره می‌شود."""
        ex = await lookup(token)
        kind = await asyncio.to_thread(_file_kind, storage, ex.gif_path)
        if kind:
            return ex, kind
        async with locks.setdefault(ex.id, asyncio.Lock()):
            ex = await lookup(token)
            kind = await asyncio.to_thread(_file_kind, storage, ex.gif_path)
            if kind:
                return ex, kind
            raw = await download(ex)
            kind = es.detect_file_type(raw) if raw else None
            if kind not in CONTENT_TYPE or (kind == "gif" and gif.inspect(raw) is None):
                raise web.HTTPServiceUnavailable()
            rel = storage.new_path(es.FOLDER["gif"], kind)
            storage.write(rel, raw)
            async with session_factory() as session:
                # فقط اگر در این فاصله ادمین GIF را عوض نکرده باشد
                done = await session.execute(update(Exercise).where(
                    Exercise.id == ex.id, Exercise.gif_path == ex.gif_path,
                    Exercise.gif_source_url == ex.gif_source_url, Exercise.gif_file_id == ex.gif_file_id,
                ).values(gif_path=rel, gif_size=len(raw)))
                await session.commit()
            if not done.rowcount:
                storage.delete(rel)
                raise web.HTTPServiceUnavailable()
            return await lookup(token), kind

    async def media(request: web.Request) -> web.StreamResponse:
        ex, kind = await local_media(request.match_info["token"])
        return web.FileResponse(storage.resolve(ex.gif_path), headers={"Content-Type": CONTENT_TYPE[kind]})

    async def page(request: web.Request) -> web.Response:
        token = request.match_info["token"]
        ex, kind = await local_media(token)
        name, src = escape(ex.name), f"/g/{token}/media"
        # GIFی که ادمین از داخل تلگرام فرستاده، MP4 است: مثل GIF خودکار، بی‌صدا و تکرارشونده
        tag = (f'<img src="{src}" alt="{name}">' if kind == "gif" else
               f'<video src="{src}" autoplay loop muted playsinline controls></video>')
        return web.Response(text=PAGE.format(title=name, body=f"<h1>{name}</h1>{tag}"), content_type="text/html")

    @web.middleware
    async def errors(request: web.Request, handler):
        """همه‌ی خطاها یک شکل دارند و هیچ جزئیاتی لو نمی‌دهند."""
        try:
            return await handler(request)
        except web.HTTPException as exc:
            status = exc.status
        except Exception:  # noqa: BLE001
            log.exception("خطا در لینک عمومی")   # مسیر درخواست (توکن) لاگ نمی‌شود
            status = 500
        text = "این لینک در دسترس نیست." if status < 500 else "فعلاً در دسترس نیست؛ کمی بعد دوباره امتحان کنید."
        return web.Response(status=404 if status < 500 else status, content_type="text/html",
                            text=PAGE.format(title=text, body=f"<h1>{text}</h1>"))

    async def harden(_request, response):
        response.headers.update(SECURITY_HEADERS)

    app = web.Application(middlewares=[errors], client_max_size=1024)
    app.on_response_prepare.append(harden)
    app.router.add_get(f"/g/{TOKEN}", page)
    app.router.add_get(f"/g/{TOKEN}/media", media)
    return app


async def start(public_url: str, port: int, session_factory, storage: LocalStorage,
                bot: Bot | None = None) -> web.AppRunner:
    runner = web.AppRunner(create_app(session_factory, storage, bot), access_log=None)
    await runner.setup()
    try:
        await web.TCPSite(runner, "0.0.0.0", port).start()
    except OSError:
        await runner.cleanup()
        raise
    public_links.base_url = public_url
    return runner


async def stop(runner: web.AppRunner) -> None:
    public_links.base_url = ""
    await runner.cleanup()
