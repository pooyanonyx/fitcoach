"""API مربی. هر درخواست: initData معتبر + مربیِ فعال + مالکیت. منطق کسب‌وکار همان سرویس‌های ربات است."""
import asyncio
from pathlib import Path

from aiogram.types import BufferedInputFile
from aiohttp import web
from sqlalchemy import select

from app.database.models import Athlete, Coach, Exercise, Role, User
from app.security.authorization import resolve_role
from app.services import (credit_service, exercise_service as es, export_service as ex_svc, html_export,
                          plan_links, program_service as ps, subscription_service as subs)
from app.utils.dates import fmt_date
from app.webapp.auth import validate

STATIC = Path(__file__).parent
HEAD = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'self'; script-src 'self' https://telegram.org; object-src 'none'"}


def fail(status: int, text: str):
    return web.json_response({"error": text}, status=status, headers=HEAD)


def add_routes(app: web.Application, session_factory, storage, bot) -> None:
    creating = asyncio.Lock()

    def api(handler):
        async def run(request):
            raw = request.headers.get("Authorization", "")
            tg_id = validate(raw[4:], bot.token) if raw.startswith("tma ") else None
            if tg_id is None:
                return fail(401, "نشست معتبر نیست؛ Mini App را از داخل ربات دوباره باز کنید.")
            async with session_factory() as s:
                user = (await s.execute(select(User).where(User.telegram_id == tg_id))).scalar_one_or_none()
                coach = None
                if user and resolve_role(tg_id, user.role, frozenset(), user.is_active) == Role.COACH:
                    coach = (await s.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
                if coach is None:
                    return fail(403, "این بخش مخصوص مربیان فعال است. در ربات @imfitcoach_bot اشتراک مربی تهیه کنید.")
                try:
                    out = await handler(request, s, coach, tg_id)
                    await s.commit()
                except (ps.ProgramError, ValueError, KeyError, TypeError) as exc:
                    await s.rollback()   # ساخت ناقص: نه برنامه‌ای می‌ماند نه اعتباری مصرف می‌شود
                    return fail(400, str(exc) if isinstance(exc, ps.ProgramError) else "ورودی نامعتبر است.")
            return web.json_response(out, headers=HEAD)
        return run

    async def owned(request, s, coach):
        p = await ps.get_for_coach(s, coach.id, int(request.match_info["id"]), fresh=True)
        if p is None:
            raise ps.ProgramError("برنامه پیدا نشد.")
        return p

    async def need_sub(s, coach):
        if not await subs.is_active(s, coach.id):
            raise ps.ProgramError("برای این کار اشتراک فعال لازم است.")

    async def me(request, s, coach, _):
        end = await subs.active_until(s, coach.id)
        rows, _total = await ps.list_for_coach(s, coach.id, limit=100)
        plans = []
        for p in rows:
            a = await s.get(Athlete, p.athlete_id) if p.athlete_id else None
            plans.append({"id": p.id, "title": p.title, "athlete": a.user.full_name if a else None,
                          "items": len(p.items), "sessions": max(len(p.days), 1),
                          "until": fmt_date(plan_links.expires_at(p)) if plan_links.alive(p) else None})
        return {"subscription": fmt_date(end) if end else None, "credits": await credit_service.summary(s, coach.id),
                "rules": credit_service.RULES, "linkRules": plan_links.RULES, "plans": plans}

    async def exercises(request, s, coach, _):
        q = request.query.get("q", "")[:60]
        rows, _total = await es.search(s, query=q or None, limit=20)
        return [{"id": e.id, "name": e.name, "group": e.muscle_group} for e in rows]

    async def create(request, s, coach, _):
        body = await request.json()
        async with creating:   # دو کلیک هم‌زمان دو برنامه نمی‌سازد
            await need_sub(s, coach)
            title = " ".join(str(body["title"]).split())
            recent, _total = await ps.list_for_coach(s, coach.id, limit=1)
            if recent and recent[0].title == title and recent[0].confirmed_at and \
                    (ps.utcnow() - ps.as_utc(recent[0].confirmed_at)).total_seconds() < 30:
                return {"id": recent[0].id}
            sessions = body["sessions"][:ps.MAX_SESSIONS]
            p = await ps.create_draft(s, coach.id, None)
            await ps.set_title(s, p, title)
            await ps.set_session_count(s, p, len(sessions))
            for i, data in enumerate(sessions):
                day = p.days[i].id if p.days else None
                if day:
                    await ps.set_session(s, p, day, title=str(data.get("title", "")), notes=str(data.get("notes", "")))
                elif data.get("notes"):
                    await ps.set_notes(s, p, str(data["notes"]))
                for it in data["items"][:ps.MAX_ITEMS]:
                    ex = await es.get_central(s, int(it["id"]))
                    if ex is None:
                        raise ps.ProgramError("یکی از حرکات دیگر در کتابخانه نیست.")
                    item = await ps.add_exercise(s, p, ex, day)
                    sets, rest = str(it.get("sets") or ""), str(it.get("rest") or "")
                    await ps.update_item(s, p, item.id, sets=min(int(sets), 99) if sets else None,
                                         reps=str(it.get("reps") or "")[:30] or None,
                                         rest_seconds=min(int(rest), 3600) if rest else None)
            await ps.complete(s, p)
            await s.commit()
            return {"id": p.id}

    async def link(request, s, coach, _):
        p = await owned(request, s, coach)
        if request.method == "DELETE":
            p.share_token = None
            return {}
        await need_sub(s, coach)
        return {"url": plan_links.create(p)}

    async def delete(request, s, coach, _):
        await plan_links.delete_plan(s, await owned(request, s, coach))
        return {}

    async def export(request, s, coach, tg_id):   # فایل ساخته و به چت خود مربی فرستاده می‌شود؛ روی سرور نمی‌ماند
        p, kind = await owned(request, s, coach), request.match_info["kind"]
        plan_links.touch(p)
        if kind == "html":
            data = (await html_export.build_html(s, storage, p, bot)).content
        else:
            view = await ex_svc.build_view(s, storage, p, (await bot.me()).username)
            if kind == "txt":
                for text in ex_svc.build_messages(view):
                    await bot.send_message(tg_id, text, parse_mode=None)
                return {}
            data = (ex_svc.build_pdf if kind == "pdf" else ex_svc.build_xlsx)(view)
        await bot.send_document(tg_id, BufferedInputFile(data, ex_svc.safe_filename(p.title, kind)))
        return {}

    def static(name, kind):
        async def serve(_request):
            return web.Response(text=(STATIC / name).read_text("utf-8"), content_type=kind, headers=HEAD)
        return serve

    r = app.router
    r.add_get("/app", static("index.html", "text/html"))
    r.add_get("/app.js", static("app.js", "application/javascript"))
    r.add_get("/api/me", api(me))
    r.add_get("/api/exercises", api(exercises))
    r.add_post("/api/plans", api(create))
    r.add_route("*", r"/api/plans/{id:\d+}/link", api(link))
    r.add_delete(r"/api/plans/{id:\d+}", api(delete))
    r.add_post(r"/api/plans/{id:\d+}/{kind:pdf|xlsx|txt|html}", api(export))
