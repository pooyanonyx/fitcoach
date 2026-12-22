"""API مربی. هر درخواست: initData معتبر + مربیِ فعال + مالکیت. منطق کسب‌وکار همان سرویس‌های ربات است."""
import asyncio
from pathlib import Path

from aiogram.types import BufferedInputFile
from aiohttp import web
from sqlalchemy import select

from app.database.models import Athlete, Coach, Exercise, Invoice, InvoiceStatus, Plan, Role, User
from app.handlers.coach.subscription import _notify_admins
from app.security.audit import record_audit
from app.services import payment_service as pay, settings_service as cfg, user_service
from app.services.notification_service import safe_send
from app.utils.text import format_card
from app.services import (credit_service, exercise_service as es, export_service as ex_svc, html_export,
                          plan_links, program_service as ps, subscription_service as subs)
from app.utils.dates import fmt_date
from app.webapp.auth import validate

STATIC = Path(__file__).parent
HEAD = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": "default-src 'self'; script-src 'self' https://telegram.org; object-src 'none'"}


def fail(status: int, text: str):
    return web.json_response({"error": text}, status=status, headers=HEAD)


def add_routes(app: web.Application, session_factory, storage, bot, settings) -> None:
    creating = asyncio.Lock()

    def api(handler, role="coach"):
        """هویت (initData) و مجوز (نقش از دیتابیس/ادمین‌های تنظیمات) جدا بررسی می‌شوند. role: any | coach | admin."""
        async def run(request):
            raw = request.headers.get("Authorization", "")
            ident = validate(raw[4:], bot.token) if raw.startswith("tma ") else None
            if ident is None:
                return fail(401, "نشست معتبر نیست؛ Mini App را از داخل ربات دوباره باز کنید.")
            tg_id = ident["id"]
            async with session_factory() as s:
                user = await user_service.get_or_create_user(s, telegram_id=tg_id, full_name=ident["name"],
                                                             username=ident["username"], admin_ids=settings.admin_ids)
                if not user.is_active:
                    return fail(403, "دسترسی شما به ربات غیرفعال شده است.")
                real = Role.ADMIN if tg_id in settings.admin_ids else user.role
                coach = None
                if real == Role.COACH:
                    coach = (await s.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
                if (role == "admin" and real != Role.ADMIN) or (role == "coach" and coach is None) or \
                        (role == "buyer" and real in (Role.ADMIN, Role.ATHLETE)):
                    return fail(403, "این بخش برای حساب شما در دسترس نیست.")
                try:
                    out = await handler(request, s, coach or user, tg_id)
                    await s.commit()
                except (ps.ProgramError, pay.PaymentError, ValueError, KeyError, TypeError) as exc:
                    await s.rollback()   # ساخت ناقص: نه برنامه‌ای می‌ماند نه اعتباری مصرف می‌شود
                    known = isinstance(exc, (ps.ProgramError, pay.PaymentError))
                    return fail(400, str(exc) if known else "ورودی نامعتبر است.")
            return web.json_response(out, headers=HEAD)
        run.role = role
        return run

    async def owned(request, s, coach):
        p = await ps.get_for_coach(s, coach.id, int(request.match_info["id"]), fresh=True)
        if p is None:
            raise ps.ProgramError("برنامه پیدا نشد.")
        return p

    async def plan_detail(request, s, coach, _):
        p = await owned(request, s, coach)
        plan_links.touch(p)
        return {"title": p.title, "notes": p.notes, "until": fmt_date(plan_links.expires_at(p)) if plan_links.alive(p) else None,
                "sessions": [{"title": ps.session_label(n, d) if d else "حرکات", "notes": d.notes if d else None,
                              "items": [{"name": i.exercise_name, "sets": i.sets, "reps": i.reps, "rest": i.rest_seconds}
                                        for i in items]} for n, d, items in ps.sessions(p)]}

    async def need_sub(s, coach):
        if not await subs.is_active(s, coach.id):
            raise ps.ProgramError("برای این کار اشتراک فعال لازم است.")

    async def me(request, s, who, tg_id):
        user = who if isinstance(who, User) else who.user
        role = "admin" if tg_id in settings.admin_ids else ("coach" if isinstance(who, Coach) else
                                                           "athlete" if user.role == Role.ATHLETE else "visitor")
        base = {"role": role, "name": user.full_name or "", "start": request.query.get("s", ""),
                "bot": "imfitcoach_bot"}
        if role == "admin":
            return base | {"pending": len((await s.execute(select(Invoice.id).where(
                Invoice.status == InvoiceStatus.RECEIPT_SENT))).all())}
        if role != "coach":
            return base
        coach = who
        end = await subs.active_until(s, coach.id)
        rows, _total = await ps.list_for_coach(s, coach.id, limit=100)
        plans = []
        for p in rows:
            a = await s.get(Athlete, p.athlete_id) if p.athlete_id else None
            plans.append({"id": p.id, "title": p.title, "athlete": a.user.full_name if a else None,
                          "items": len(p.items), "sessions": max(len(p.days), 1),
                          "until": fmt_date(plan_links.expires_at(p)) if plan_links.alive(p) else None})
        return base | {"subscription": fmt_date(end) if end else None, "credits": await credit_service.summary(s, coach.id),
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

    def inv_json(i):
        return {"id": i.id, "plan": subs.PLAN_LABEL[i.plan], "amount": i.amount, "status": pay.STATUS_LABEL[i.status],
                "open": i.status == InvoiceStatus.PENDING and not pay.is_expired(i)}

    async def shop(request, s, user, _):
        return {"monthly": await cfg.get_value(s, settings, "price_monthly"), "yearly": await cfg.get_value(s, settings, "price_yearly"),
                "card": format_card(await cfg.get_value(s, settings, "card_number") or ""), "credits": credit_service.PER_SUBSCRIPTION,
                "rules": credit_service.RULES}

    async def my_invoices(request, s, user, _):
        user = user if isinstance(user, User) else user.user
        coach = (await s.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
        rows = [] if coach is None else (await s.execute(select(Invoice).where(Invoice.coach_id == coach.id)
                                                         .order_by(Invoice.id.desc()).limit(20))).scalars().all()
        return [inv_json(i) for i in rows]

    async def new_invoice(request, s, who, _):
        user = who if isinstance(who, User) else who.user
        coach = await pay.coach_for_purchase(s, user.id)
        inv = await pay.create_invoice(s, settings, coach.id, Plan((await request.json())["plan"]))
        return inv_json(inv) | {"card": format_card(inv.card_number or "")}

    async def receipt(request, s, who, _):
        user = who if isinstance(who, User) else who.user
        coach = await pay.coach_for_purchase(s, user.id)
        inv = await pay.get_open_invoice(s, coach.id, int(request.match_info["id"]))
        if inv is None:
            raise pay.PaymentError("فاکتور باز پیدا نشد یا منقضی شده است.")
        form, path, file_id, fhash = await request.post(), None, None, None
        text = str(form.get("text") or "").strip()[:1000] or None
        image = form.get("image")
        if image is not None and getattr(image, "file", None):
            raw = image.file.read(10 * 1024 * 1024 + 1)
            if len(raw) > 10 * 1024 * 1024 or es.detect_file_type(raw) not in ("jpg", "png"):
                raise pay.PaymentError("فقط تصویر JPG یا PNG تا ۱۰MB.")
            fhash, path = pay.sha256(raw), storage.new_path("receipts", es.detect_file_type(raw))
            storage.write(path, raw)
            sent = await bot.send_photo(next(iter(settings.admin_ids)), BufferedInputFile(raw, "receipt.jpg"),
                                        caption=f"رسید فاکتور #{inv.id} (Mini App)")
            file_id = sent.photo[-1].file_id
        if not (file_id or text):
            raise pay.PaymentError("عکس رسید یا متن آن را بفرستید.")
        await pay.submit_receipt(s, inv, file_id=file_id, path=path, file_hash=fhash, text=text)
        await s.commit()
        await _notify_admins(bot, s, settings, inv)
        return {}

    async def admin_payments(request, s, admin, _):
        rows = (await s.execute(select(Invoice).where(Invoice.status == InvoiceStatus.RECEIPT_SENT).order_by(Invoice.id))).scalars().all()
        return [inv_json(i) | {"who": i.coach.user.full_name or str(i.coach.user.telegram_id), "text": i.receipt_text} for i in rows]

    async def admin_review(request, s, admin, tg_id):
        iid, act = int(request.match_info["id"]), request.match_info["act"]
        if act == "approve":
            await pay.approve(s, iid, admin.id)
            msg = "✅ پرداخت شما تأیید شد؛ حساب مربی شما فعال است. Mini App را دوباره باز کنید."
        else:
            await pay.reject(s, iid, admin.id, str((await request.json()).get("reason") or "")[:300] or None)
            msg = "❌ رسید شما رد شد. می‌توانید فاکتور جدید بسازید."
        inv = await s.get(Invoice, iid)
        await s.commit()
        await safe_send(bot, inv.coach.user.telegram_id, msg)
        return {}

    async def admin_coaches(request, s, admin, _):
        q = request.query.get("q", "")[:40]
        stmt = select(Coach).join(User, User.id == Coach.user_id).where(User.role == Role.COACH)
        if q:
            stmt = stmt.where(User.full_name.ilike(f"%{q}%") | User.username.ilike(f"%{q}%"))
        out = []
        for c in (await s.execute(stmt.order_by(Coach.id.desc()).limit(30))).scalars():
            end = await subs.active_until(s, c.id)
            out.append({"id": c.id, "name": c.user.full_name or str(c.user.telegram_id), "active": c.user.is_active,
                        "until": fmt_date(end) if end else None, "credits": await credit_service.balance(s, c.id)})
        return out

    async def admin_action(request, s, admin, tg_id):
        c, body = await s.get(Coach, int(request.match_info["id"])), await request.json()
        kind, value = body["type"], int(body.get("value") or 0)
        if c is None:
            raise ps.ProgramError("مربی پیدا نشد.")
        if kind == "days" and value > 0:
            await subs.grant_days(s, c.id, min(value, 3650), Plan.MANUAL)
        elif kind == "days":
            await subs.reduce_time(s, c.id, -value or None)
        elif kind == "credits":
            value = max(-await credit_service.balance(s, c.id), min(value, 1000))   # مانده منفی نمی‌شود
            await credit_service.add(s, c.id, value, "admin", actor=admin.id)
        elif kind == "toggle":
            c.user.is_active = not c.user.is_active
        else:
            raise ValueError
        await record_audit(s, action=f"admin.{kind}", actor_user_id=admin.id, actor_telegram_id=tg_id,
                           target_type="coach", target_id=c.id, details={"value": value})
        return {}

    def static(name, kind):
        async def serve(_request):
            return web.Response(text=(STATIC / name).read_text("utf-8"), content_type=kind, headers=HEAD)
        return serve

    r = app.router
    r.add_get("/app", static("index.html", "text/html"))
    r.add_get("/app.js", static("app.js", "application/javascript"))
    r.add_get("/api/me", api(me, 'any'))
    r.add_get("/api/exercises", api(exercises))
    r.add_get("/api/shop", api(shop, "buyer"))
    r.add_get("/api/invoices", api(my_invoices, "buyer"))
    r.add_post("/api/invoices", api(new_invoice, "buyer"))
    r.add_post(r"/api/invoices/{id:\d+}/receipt", api(receipt, "buyer"))
    r.add_get(r"/api/plans/{id:\d+}", api(plan_detail))
    r.add_get("/api/admin/payments", api(admin_payments, "admin"))
    r.add_post(r"/api/admin/payments/{id:\d+}/{act:approve|reject}", api(admin_review, "admin"))
    r.add_get("/api/admin/coaches", api(admin_coaches, "admin"))
    r.add_post(r"/api/admin/coaches/{id:\d+}", api(admin_action, "admin"))
    r.add_post("/api/plans", api(create))
    r.add_route("*", r"/api/plans/{id:\d+}/link", api(link))
    r.add_delete(r"/api/plans/{id:\d+}", api(delete))
    r.add_post(r"/api/plans/{id:\d+}/{kind:pdf|xlsx|txt|html}", api(export))
