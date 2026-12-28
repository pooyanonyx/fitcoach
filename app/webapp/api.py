"""API مربی/ادمین/خریدار Mini App.

هر درخواست: initData معتبر تلگرام + بررسی مجوز در سرور از دیتابیس و ADMIN_IDS + مالکیت داده.
منطق کسب‌وکار همان سرویس‌های ربات است؛ هیچ منطق مالی/اعتباری جداگانه‌ای اینجا نیست.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import time
from collections import defaultdict, deque
from pathlib import Path

from aiogram.exceptions import TelegramAPIError
from aiogram.types import BufferedInputFile
from aiohttp import web
from sqlalchemy import and_, case, func, select

from app.database.models import (
    ActivityEvent, Coach, CreditEntry, DiscountCode, Exercise, ExportQuota, Invoice, InvoiceStatus, Plan, Product, Program,
    Referral, Role, TrainingCycle, User, WalletTransaction,
)
from app.security.audit import record_audit
from app.security.authorization import AuthContext
from app.services import (
    activity_service, admin_message_service as amsg, admin_user_service, analytics_service, branding, cleanup_service, credit_service, cycle_service, discount_service as disc, entitlement_service, exercise_service as es,
    export_quota_service as eqs, export_service as ex_svc, food_service, gif, notification_service, nutrition_service, payment_service as pay, plan_links,
    program_service as ps, referral_service as refs, settings_service as cfg, subscription_service as subs,
    user_service, wallet_service as wallet,
)
from app.services.notification_service import safe_send
from app.services.payment_notify import review_caption, review_keyboard, send_review
from app.services.storage import LocalStorage, delete_after_commit
from datetime import timedelta, timezone
from app.utils.dates import TEHRAN, as_utc, fmt_date, utcnow
from app.utils.text import clean_text, format_card
from app.webapp.auth import validate

STATIC = Path(__file__).parent
LOGO_FILE = Path(__file__).resolve().parents[2] / "assets" / "logo.png"
LOGO_MAX_BYTES = 2 * 1024 * 1024
REQUEST_REPLAY_SECONDS = 24 * 3600
MAX_ROW_ID = 2**31 - 1
CSP = ("default-src 'self'; script-src 'self' https://telegram.org; object-src 'none'; "
       "img-src 'self' data: blob:; media-src 'self' blob:; font-src 'self'; style-src 'self' 'unsafe-inline'")
HEAD = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer",
        "Content-Security-Policy": CSP}
MEDIA_TYPES = {"gif": "image/gif", "mp4": "video/mp4", "jpg": "image/jpeg", "png": "image/png"}
_UNSET = object()
log = logging.getLogger(__name__)
ALLOWED_ERRORS = (ps.ProgramError, pay.PaymentError, wallet.WalletError, refs.ReferralError,
                  disc.DiscountError, es.ExerciseError, admin_user_service.AdminUserError, eqs.ExportQuotaError,
                  nutrition_service.NutritionError, amsg.MessageError, ValueError, KeyError, TypeError, OverflowError)


def fail(status: int, text: str, code: str | None = None):
    data = {"error": text}
    if code:
        data["code"] = code
    return web.json_response(data, status=status, headers=HEAD)


FONTS = Path(__file__).resolve().parents[2] / "assets" / "fonts"
# Endpoints where repeated calls can be used to guess discount / referral codes or spam invoices.
LIMITED = ("/api/checkout/quote", "/api/referral/apply", "/api/invoices")
RATE, WINDOW = 30, 60.0


def add_routes(app: web.Application, session_factory, storage: LocalStorage, bot, settings) -> None:
    locks: dict = {}
    hits: dict[int, deque] = defaultdict(deque)

    def too_many(tg_id: int) -> bool:
        now, q = time.monotonic(), hits[tg_id]
        while q and now - q[0] > WINDOW:
            q.popleft()
        if len(q) >= RATE:
            return True
        q.append(now)
        return False

    def digest(body: dict) -> str:
        return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:32]

    in_flight: set[tuple] = set()

    def lock_for(key) -> asyncio.Lock:
        if key not in locks:
            locks[key] = asyncio.Lock()
        return locks[key]

    async def json_body(request) -> dict:
        body = await request.json()   # malformed JSON raises ValueError -> 400
        if not isinstance(body, dict):
            raise ValueError("JSON object expected")
        return body

    def api(handler, role="coach"):
        """هویت (initData) و مجوز (نقش از دیتابیس/ADMIN_IDS) جدا بررسی می‌شوند.
        role: any | buyer | coach | member | admin.
        """
        async def run(request):
            raw = request.headers.get("Authorization", "")
            ident = validate(raw[4:], bot.token) if raw.startswith("tma ") else None
            if ident is None:
                return fail(401, "نشست معتبر نیست؛ Mini App را از داخل ربات دوباره باز کنید.")
            tg_id = ident["id"]
            row_id = request.match_info.get("id")
            if row_id is not None and int(row_id) > MAX_ROW_ID:   # would overflow the database integer
                return fail(404, "پیدا نشد.")
            if request.method == "POST" and request.path in LIMITED and too_many(tg_id):
                return fail(429, "درخواست‌ها زیاد است؛ کمی بعد دوباره تلاش کنید.")
            busy = None
            # آپلود فایل (multipart) خوانده نمی‌شود: بدنه‌اش جریانی است و جایگزینی رسانه تکرارپذیر است.
            if role == "admin" and request.method == "POST" and not request.content_type.startswith("multipart/"):
                busy = (tg_id, request.path, hashlib.sha256(await request.read()).digest())
                if busy in in_flight:
                    return fail(409, "همین درخواست در حال انجام است.")
                in_flight.add(busy)
            try:
                async with session_factory() as s:
                    user = await user_service.get_or_create_user(
                        s, telegram_id=tg_id, full_name=ident["name"], username=ident["username"],
                        admin_ids=settings.admin_ids)
                    if not user.is_active and tg_id not in settings.admin_ids:
                        return fail(403, "دسترسی شما به ربات غیرفعال شده است.")
                    real = Role.ADMIN if tg_id in settings.admin_ids else user.role
                    coach = None
                    if user.role == Role.COACH:
                        coach = (await s.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
                    if role == "admin" and real != Role.ADMIN:
                        return fail(403, "این بخش فقط برای مدیر سیستم است.")
                    if role == "coach" and (real != Role.COACH or coach is None):
                        return fail(403, "حساب شما هنوز به‌عنوان مربی فعال نشده است؛ ابتدا اشتراک تهیه کنید یا با پشتیبانی تماس بگیرید.")
                    if role == "coach" and coach is not None and coach.demo_expires_at is not None \
                            and coach.demo_converted_at is None and as_utc(coach.demo_expires_at) <= utcnow() \
                            and not await subs.is_active(s, coach.id):
                        return fail(403, "دوره‌ی آزمایشی ۳ روزه‌ی شما به پایان رسیده است. برای ادامه اشتراک تهیه کنید.")
                    if role == "member" and real not in (Role.ADMIN, Role.COACH):
                        return fail(403, "این بخش برای حساب شما در دسترس نیست.")
                    if role == "buyer" and real in (Role.ADMIN, Role.ATHLETE):
                        return fail(403, "این بخش برای حساب شما در دسترس نیست.")
                    who = coach if (coach is not None and real == Role.COACH) else user
                    try:
                        out = await handler(request, s, who, tg_id)
                        if isinstance(out, web.StreamResponse):
                            await s.commit()
                            return out
                        await s.commit()
                    except ALLOWED_ERRORS as exc:
                        await s.rollback()
                        known = isinstance(exc, (ps.ProgramError, pay.PaymentError, wallet.WalletError,
                                                 refs.ReferralError, disc.DiscountError, es.ExerciseError,
                                                 admin_user_service.AdminUserError, eqs.ExportQuotaError,
                                                 nutrition_service.NutritionError, amsg.MessageError))
                        if isinstance(exc, ps.InsufficientCreditError):
                            return fail(400, str(exc), code="insufficient_credit")
                        return fail(400, str(exc) if known else "ورودی نامعتبر است.")
                return web.json_response(out, headers=HEAD)
            finally:
                if busy:
                    in_flight.discard(busy)
        run.role = role
        return run

    delivery_tasks: set[asyncio.Task] = set()

    async def deliver_review(invoice_id: int, raw: bytes | None) -> None:
        """Background: send the receipt to admins after the API already answered."""
        try:
            async with session_factory() as ds:
                inv = await ds.get(Invoice, invoice_id)
                if inv is None:
                    return
                dup = await pay.find_duplicate(ds, inv.receipt_hash, inv.id) if inv.receipt_hash else None
                admins = list(settings.admin_ids)
                pending = admins
                if raw is not None and admins:
                    first = admins[0]
                    try:
                        sent = await bot.send_photo(
                            first, BufferedInputFile(raw, "receipt.jpg"),
                            caption=review_caption(inv, dup), reply_markup=review_keyboard(inv.id))
                        inv.receipt_file_id = sent.photo[-1].file_id
                        await ds.commit()
                        pending = admins[1:]
                    except asyncio.CancelledError:
                        raise
                    except Exception as exc:  # noqa: BLE001 (receipt is already saved; try other admins)
                        log.warning("ارسال رسید به ادمین اول ناموفق | admin=%s | %s", first, exc)
                for admin_id in pending:
                    await send_review(bot, admin_id, inv, dup)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 (delivery failure must never affect the saved receipt)
            log.exception("تحویل رسید فاکتور #%s به ادمین‌ها ناموفق بود", invoice_id)

    async def need_sub(s, coach):
        if not (await entitlement_service.for_coach(s, coach)).can_create_plan:
            raise ps.ProgramError("برای این کار اشتراک فعال لازم است.")

    async def owned(request, s, coach):
        p = await ps.get_for_coach(s, coach.id, int(request.match_info["id"]), fresh=True)
        if p is None:
            raise ps.ProgramError("برنامه پیدا نشد.")
        return p

    async def admin_ctx(s, admin, tg_id):
        return AuthContext(telegram_id=tg_id, user_id=admin.id, role=Role.ADMIN)

    # ---------------- serializers ----------------
    def credit_row(e):
        return {"id": e.id, "amount": e.amount, "source": e.source, "created": fmt_date(e.created_at, True)}

    def wallet_row(t):
        return {"id": t.id, "amount": t.amount, "before": t.balance_before, "after": t.balance_after,
                "kind": t.kind, "status": t.status, "description": t.description,
                "created": fmt_date(t.created_at, True)}

    def inv_json(i: Invoice):
        product_title = i.product.title if i.product_id and i.product is not None else None
        label = product_title or subs.PLAN_LABEL.get(i.plan, i.plan.value)
        return {"id": i.id, "plan": label, "planKey": i.plan.value, "product_id": i.product_id,
                "amount": i.amount, "original": i.original_amount if i.original_amount is not None else i.amount,
                "wallet_used": i.wallet_used or 0, "credits": i.credits or 0,
                "discount_amount": i.discount_amount or 0, "discount_code_id": i.discount_code_id,
                "referral_code": i.referral_code,
                "status": pay.STATUS_LABEL[i.status], "statusKey": i.status.value,
                "open": i.status == InvoiceStatus.PENDING and not pay.is_expired(i),
                "reject_reason": i.reject_reason, "created": fmt_date(i.created_at, True),
                "who": i.coach.user.full_name or str(i.coach.user.telegram_id),
                "card": format_card(i.card_number or ""), "card_owner": i.card_owner or "",   # snapshot at issue
                "text": i.receipt_text, "has_receipt": bool(i.receipt_path or i.receipt_file_id),
                "receipt_hash": i.receipt_hash}

    async def plan_summary(s, p: Program, sub_ends_at=_UNSET):
        athlete = await ps.athlete_of_program(s, p) if p.athlete_id is not None else None
        if sub_ends_at is _UNSET:
            sub_ends_at = await subs.active_until(s, p.coach_id)
        retention = plan_links.retention_until(p, sub_ends_at)
        return {"id": p.id, "title": p.title, "athlete": ps.athlete_display(p, athlete) or None,
                "weight": p.athlete_weight, "height": p.athlete_height,
                "items": len(p.items), "sessions": max(len(p.days), 1),
                "status": p.status.value, "confirmed": p.confirmed_at is not None,
                "created": fmt_date(p.created_at), "updated": fmt_date(p.updated_at),
                "until": (fmt_date(plan_links.expires_at(p, sub_ends_at), True)
                          if plan_links.alive(p, sub_ends_at) else None),
                "retention": fmt_date(retention, True) if retention else None,
                "has_nutrition": nutrition_service.has_content(await nutrition_service.current(s, p.id))}

    def ex_summary(e: Exercise, *, admin: bool = False):
        data = {"id": e.id, "name": e.name, "group": e.muscle_group,
                "media": [k for k in es.KINDS if es.has_kind(e, k)],
                "equipment": es.equipment_text(e) or None,
                "video_url": e.video_url if e.video_url else None}
        if admin:
            data |= {"video_url": e.video_url, "instructions": e.instructions,
                     "sizes": {"gif": e.gif_size, "image": e.image_size, "mp4": e.video_size},
                     "source": e.source, "archived": e.is_archived}
        elif es.is_persian(e.instructions):
            data["instructions"] = e.instructions
        return data

    # ---------------- me / profile ----------------
    async def me(request, s, who, tg_id):
        user = who if isinstance(who, User) else who.user
        coach = who if isinstance(who, Coach) else None
        role = "admin" if tg_id in settings.admin_ids else (
            "coach" if isinstance(who, Coach) and user.role == Role.COACH
            else "athlete" if user.role == Role.ATHLETE else "visitor")
        personal = await user_service.ensure_personal_code(s, user)
        base = {"role": role, "name": user.full_name or "", "username": user.username or "",
                "display_name": coach.display_name if coach else None,
                "personal_code": personal,
                "activeReferralCode": await refs.get_active_code(s, user),
                "bot": "imfitcoach_bot",
                "start": request.query.get("s", "")}
        if role == "admin":
            pending = await s.scalar(select(Invoice.id).where(Invoice.status == InvoiceStatus.RECEIPT_SENT).limit(1))
            return base | {"pending": 1 if pending else 0}
        if role != "coach":
            refer = await refs.get_for_user(s, user.id)
            return base | {"referral": ({"status": refer.status,
                                         "reward": refer.referred_reward or refs.BUYER_REWARD} if refer else None)}
        snap = await subs.status_snapshot(s, coach)
        end = snap["end"]
        rows, _total = await ps.list_for_coach(s, coach.id, limit=100)
        plans = [await plan_summary(s, p, end) for p in rows]
        code = await refs.get_or_create_code(s, coach)
        return base | {
            "branding": branding.branding_dict(coach),
            "subscription": fmt_date(end) if end else None,
            "subscriptionActive": snap["active"],
            "subscriptionDaysLeft": snap["days_left"],
            "demoActive": snap["demo_active"],
            "demoExpiresAt": fmt_date(snap["demo_ends_at"], True) if snap["demo_ends_at"] else None,
            "demoDaysLeft": snap["demo_days_left"],
            "demoConverted": coach.demo_converted_at is not None,
            "subscriptionPlan": snap["plan"],
            "credits": await credit_service.breakdown(s, coach.id),
            "creditSummary": await credit_service.summary(s, coach.id),
            "creditCosts": await credit_service.pricing(s),
            "rules": await credit_service.rules(s), "linkRules": plan_links.RULES,
            "retention": cleanup_service.NOTICE,
            "wallet": await wallet.balance(s, coach.id),
            "referral_code": code, "referral_link": refs.referral_link(code),
            "plans": plans,
        }

    async def profile(request, s, who, _):
        if not isinstance(who, Coach):
            raise ps.ProgramError("فقط مربی می‌تواند پروفایل را تغییر دهد.")
        body = await json_body(request)
        old = {"display_name": who.display_name, "contact_phone": who.contact_phone,
               "contact_telegram": who.contact_telegram, "contact_instagram": who.contact_instagram,
               "brand_color": who.brand_color}
        changed = False
        try:
            if "display_name" in body:
                who.display_name = branding.clean_display_name(body.get("display_name"))
                changed = True
            if "contact_phone" in body:
                who.contact_phone = branding.clean_phone(body.get("contact_phone"))
                changed = True
            if "contact_telegram" in body:
                who.contact_telegram = branding.clean_telegram(body.get("contact_telegram"))
                changed = True
            if "contact_instagram" in body:
                who.contact_instagram = branding.clean_instagram(body.get("contact_instagram"))
                changed = True
            if "brand_color" in body:
                who.brand_color = branding.clean_color(body.get("brand_color"))
                changed = True
        except ValueError as exc:
            raise ps.ProgramError(str(exc)) from exc
        if not changed:
            raise ps.ProgramError("داده‌ای برای ذخیره ارسال نشد.")
        new = {"display_name": who.display_name, "contact_phone": who.contact_phone,
               "contact_telegram": who.contact_telegram, "contact_instagram": who.contact_instagram,
               "brand_color": who.brand_color}
        await activity_service.record(s, actor_user_id=who.user_id, target_coach_id=who.id,
                                     event_type="profile.updated", entity_type="coach", entity_id=str(who.id),
                                     summary="پروفایل مربی به‌روزرسانی شد", old_value=old, new_value=new)
        return {"display_name": who.display_name or "", "branding": branding.branding_dict(who)}

    async def profile_logo(request, s, coach, _):
        if request.method == "GET":
            if not coach.logo_path or not storage.exists(coach.logo_path):
                raise web.HTTPNotFound(text="not found", headers=HEAD)
            raw = storage.read(coach.logo_path)
            ftype = es.detect_file_type(raw)
            return web.Response(body=raw, content_type=MEDIA_TYPES.get(ftype, "application/octet-stream"),
                                headers=HEAD)
        if request.method == "DELETE":
            old = coach.logo_path
            coach.logo_path = None
            delete_after_commit(s, storage, old)
            await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                         event_type="profile.updated", entity_type="coach", entity_id=str(coach.id),
                                         summary="لوگوی صفحه‌ی عمومی حذف شد")
            return {"has_logo": False}
        form = await request.post()
        upload = form.get("image") or form.get("file")
        if upload is None or not getattr(upload, "file", None):
            raise ps.ProgramError("فایل لوگو را انتخاب کنید.")
        raw = upload.file.read(LOGO_MAX_BYTES + 1)
        if len(raw) > LOGO_MAX_BYTES:
            raise ps.ProgramError("حجم لوگو حداکثر ۲ مگابایت است.")
        if es.detect_file_type(raw) not in ("jpg", "png"):
            raise ps.ProgramError("فقط تصویر JPG یا PNG برای لوگو مجاز است.")
        rel = storage.new_path("branding", es.detect_file_type(raw))
        storage.write(rel, raw)
        old = coach.logo_path
        try:
            coach.logo_path = rel
            await s.flush()
            delete_after_commit(s, storage, old)
        except Exception:
            storage.delete(rel)
            raise
        await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                     event_type="profile.updated", entity_type="coach", entity_id=str(coach.id),
                                     summary="لوگوی صفحه‌ی عمومی به‌روزرسانی شد")
        return {"has_logo": True}

    # ---------------- plans ----------------
    async def plan_list(request, s, coach, _):
        rows, _total = await ps.list_for_coach(s, coach.id, limit=100)
        end = await subs.active_until(s, coach.id)
        return [await plan_summary(s, p, end) for p in rows]

    async def plan_detail(request, s, coach, _):
        p = await owned(request, s, coach)
        if p.confirmed_at is not None:
            plan_links.touch(p)
        return await plan_detail_for(s, p)

    async def _apply_sessions(s, p, sessions, notes_fallback=None):
        await ps.apply_sessions(s, p, sessions, notes_fallback=notes_fallback)

    def _athlete_from_body(body):
        a = body.get("athlete") if isinstance(body.get("athlete"), dict) else {}
        name = clean_text(a.get("name", body.get("athlete_name", "")), 120)
        weight = clean_text(a.get("weight", body.get("athlete_weight", "")), 20) or None
        height = clean_text(a.get("height", body.get("athlete_height", "")), 20) or None
        notes = str(a.get("notes", body.get("athlete_notes", "")) or "").strip()[:1000] or None
        return name, weight, height, notes

    async def create_plan(request, s, coach, _):
        body = await json_body(request)
        if not isinstance(body, dict):
            raise ps.ProgramError("ساختار درخواست نامعتبر است.")
        async with lock_for(coach.id):
            await need_sub(s, coach)
            title = " ".join(str(body.get("title") or "").split())[:120]
            if len(title) < 2:
                raise ps.ProgramError("نام برنامه خیلی کوتاه است.")
            # The client sends a unique request_id per editor session. A retry or
            # double tap with the same request_id returns the plan already made.
            # A new editor session has a new request_id, so an intentionally
            # identical plan is created normally.
            request_id = str(body.get("request_id") or "").strip()[:64] or None
            request_hash = digest({k: v for k, v in body.items() if k not in ("edit_id", "request_id")})
            if request_id:
                recent = (await s.execute(select(ActivityEvent).where(
                    ActivityEvent.target_coach_id == coach.id, ActivityEvent.event_type == "plan.created")
                    .order_by(ActivityEvent.id.desc()).limit(20))).scalars().all()
                now = utcnow()
                for ev in recent:
                    nv = ev.new_value or {}
                    if nv.get("request_id") != request_id or nv.get("request") != request_hash:
                        continue
                    if (now - as_utc(ev.created_at)).total_seconds() >= REQUEST_REPLAY_SECONDS:
                        break
                    done = await ps.get_for_coach(s, coach.id, int(ev.entity_id), fresh=True)
                    if done is not None:
                        return await plan_detail_for(s, done)
                    break
            if body.get("copy_from"):
                src = await ps.get_for_coach(s, coach.id, int(body["copy_from"]), fresh=True)
                if src is None:
                    raise ps.ProgramError("برنامه‌ی مبدأ پیدا نشد.")
                p = await ps.copy_plan(s, coach.id, src)
                await ps.set_title(s, p, title)
                name, weight, height, notes = _athlete_from_body(body)
                if any(k in body for k in ("athlete", "athlete_name", "athlete_weight", "athlete_height", "athlete_notes")):
                    if not name:
                        name = ps.athlete_display(src, await ps.athlete_of_program(s, src))
                    await ps.set_athlete_info(s, p, name=name or None, weight=weight, height=height, notes=notes)
                if body.get("sessions"):
                    await _apply_sessions(s, p, body["sessions"], notes_fallback=False)
            else:
                name, weight, height, notes = _athlete_from_body(body)
                p = await ps.create_draft(s, coach.id, None)
                await ps.set_title(s, p, title)
                if any(k in body for k in ("athlete", "athlete_name", "athlete_weight", "athlete_height", "athlete_notes")):
                    await ps.set_athlete_info(s, p, name=name or None, weight=weight, height=height, notes=notes)
                await _apply_sessions(s, p, body.get("sessions"), notes_fallback=False)
            if body.get("notes") is not None:
                await ps.set_notes(s, p, str(body["notes"]))
            if "nutrition" in body:
                await nutrition_service.save(s, p, body.get("nutrition"))
            await ps.complete(s, p)
            plan_links.touch(p)
            await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                         event_type="plan.created", entity_type="program", entity_id=str(p.id),
                                         summary=f"برنامه {title} ساخته شد",
                                         new_value={"request": request_hash, "request_id": request_id})
            await s.commit()
            return await plan_detail_for(s, p)

    def _sessions_data(p):
        return [{"title": d.title if d else "", "label": ps.session_label(n, d), "notes": d.notes if d else None,
                 "items": [{"id": it.id, "exercise_id": it.exercise_id, "name": it.exercise_name,
                            "sets": it.sets, "reps": it.reps, "rest": it.rest_seconds, "notes": it.notes,
                            "media": ([k for k in es.KINDS if es.has_kind(it.exercise, k)] if it.exercise else [])}
                           for it in items]}
                for n, d, items in ps.sessions(p, with_empty=True)]

    async def template_summary(s, t):
        return {"id": t.id, "title": t.title, "sessions": max(len(t.days), 1), "items": len(t.items),
                "has_nutrition": nutrition_service.has_content(await nutrition_service.current(s, t.id)),
                "updated": fmt_date(t.updated_at)}

    async def templates(request, s, coach, _):
        if request.method == "GET":
            return [await template_summary(s, t) for t in await ps.list_templates(s, coach.id)]
        body = await json_body(request)
        try:
            plan_id = int(body.get("plan_id") or 0)
        except (TypeError, ValueError):
            raise ps.ProgramError("برنامه پیدا نشد.")
        source = await ps.get_for_coach(s, coach.id, plan_id, fresh=True)
        if source is None:
            raise ps.ProgramError("برنامه پیدا نشد.")
        t = await ps.save_as_template(s, coach.id, source)
        await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                     event_type="template.saved", entity_type="program", entity_id=str(t.id),
                                     summary=f"قالب «{t.title}» ذخیره شد")
        return await template_summary(s, t)

    async def template_detail(request, s, coach, _):
        t = await ps.get_template(s, coach.id, int(request.match_info["id"]))
        if t is None:
            raise ps.ProgramError("قالب پیدا نشد.")
        if request.method == "DELETE":
            await ps.delete_template(s, coach.id, t.id)
            await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                         event_type="template.deleted", entity_type="program", entity_id=str(t.id),
                                         summary=f"قالب «{t.title}» حذف شد")
            return {}
        nutrition = await nutrition_service.current(s, t.id)
        return {"id": t.id, "title": t.title, "notes": t.notes or "",
                "sessionsData": _sessions_data(t), "nutrition": nutrition_service.as_dict(nutrition)}

    async def food_search(request, s, coach, _):
        return food_service.search(request.query.get("q", "")[:60], request.query.get("category", "")[:24],
                                   limit=int(request.query.get("limit", 20) or 20),
                                   offset=int(request.query.get("offset", 0) or 0))

    async def plan_detail_for(s, p):
        athlete = await ps.athlete_of_program(s, p)
        sub_ends_at = await subs.active_until(s, p.coach_id)
        sessions = _sessions_data(p)
        out = await plan_summary(s, p, sub_ends_at)
        nutrition = await nutrition_service.current(s, p.id)
        return out | {"notes": p.notes, "athlete_name": p.athlete_name or ps.athlete_display(p, athlete),
                      "athlete_weight": p.athlete_weight, "athlete_height": p.athlete_height,
                      "athlete_notes": p.athlete_notes, "has_link": bool(p.share_token),
                      "link_url": plan_links.current_url(p, sub_ends_at),
                      "sessionsData": sessions, "nutrition": nutrition_service.as_dict(nutrition)}

    async def plan_state(s, p: Program) -> list:
        """Everything a coach can edit, without row ids (saving recreates them)."""
        nutrition = await nutrition_service.current(s, p.id)
        return [p.title, p.notes, p.athlete_id, p.athlete_name, p.athlete_weight, p.athlete_height, p.athlete_notes,
                [[d.title if d else "", d.notes if d else None,
                  [[i.exercise_id, i.sets, i.reps, i.rest_seconds, i.notes] for i in items]]
                 for _, d, items in ps.sessions(p, with_empty=True)],
                nutrition_service.editable(nutrition)]

    async def edit_plan(request, s, coach, _):
        body = await json_body(request)
        async with lock_for(coach.id):
            p = await owned(request, s, coach)
            await need_sub(s, coach)
            if p.status.value == "ARCHIVED":
                raise ps.ProgramError("برنامه‌ی بایگانی‌شده قابل ویرایش نیست.")
            was_confirmed = p.confirmed_at is not None
            # ویرایش برنامه‌ی ذخیره‌شده ۱ اعتبار می‌خواهد؛ edit_id از کلاینت برای جلوگیری از شارژ دوباره است
            edit_id = str(body.get("edit_id") or "").strip()[:40] or None
            before = await plan_state(s, p)
            has_athlete_fields = any(k in body for k in ("athlete", "athlete_name", "athlete_weight",
                                                         "athlete_height", "athlete_notes"))
            if "athlete" in body or "athlete_name" in body:
                n, w, h, no = _athlete_from_body(body)
                await ps.update_athlete_info(s, p, name=n, weight=w, height=h, notes=no, charge=False)
            elif has_athlete_fields:
                old_athlete = await ps.athlete_of_program(s, p)
                _, w, h, no = _athlete_from_body(body)
                await ps.update_athlete_info(s, p, name=ps.athlete_display(p, old_athlete),
                                             weight=w, height=h, notes=no, charge=False)
            if "title" in body:
                await ps.set_title(s, p, str(body["title"]))
            if "notes" in body:
                await ps.set_notes(s, p, str(body["notes"] or ""))
            if "sessions" in body:
                await _apply_sessions(s, p, body["sessions"], notes_fallback=False)
            if "nutrition" in body:
                await nutrition_service.save(s, p, body.get("nutrition"))
            if p.confirmed_at is None:
                await ps.complete(s, p)   # ساخت/کپی تازه: ۱ اعتبار هنگام تأیید
            else:
                if not p.items:
                    saved_nutrition = await nutrition_service.current(s, p.id)
                    if not nutrition_service.has_content(saved_nutrition):
                        raise ps.ProgramError("برنامه باید حداقل یک حرکت یا بخش غذایی داشته باشد.")
                if was_confirmed:
                    after = await plan_state(s, p)
                    # A request that changes nothing (no-op or an identical retry) is free.
                    if after != before:
                        token = edit_id
                        # Replaying an id for different content is a new paid edit.
                        if edit_id and (await s.execute(select(CreditEntry.id).where(
                                CreditEntry.ref == f"edit:{p.id}:{edit_id}"[:60]))).first():
                            token = (edit_id[:20] + ":" + secrets.token_hex(6))[:40]
                        await ps.charge_edit(s, p, token)
            if p.confirmed_at is not None:
                plan_links.touch(p)
            await s.commit()
            return await plan_detail_for(s, p)

    async def delete_plan(request, s, coach, _):
        p = await owned(request, s, coach)
        await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                     event_type="plan.deleted", entity_type="program", entity_id=str(p.id),
                                     summary=f"برنامه {p.title} حذف شد")
        await plan_links.delete_plan(s, p)
        return {}

    async def link(request, s, coach, _):
        p = await owned(request, s, coach)
        if request.method == "DELETE":
            p.share_token = None
            return {}
        await need_sub(s, coach)
        sub_ends_at = await subs.active_until(s, coach.id)
        return {"url": plan_links.ensure(p, sub_ends_at),
                "until": fmt_date(plan_links.expires_at(p, sub_ends_at), True)}

    # ---------------- training cycles ----------------
    async def owned_cycle(request, s, coach):
        c = await cycle_service.get_for_coach(s, coach.id, int(request.match_info["id"]), fresh=True)
        if c is None:
            raise cycle_service.CycleError("چرخه پیدا نشد.")
        return c

    async def cycle_detail_for(s, c):
        d = await cycle_service.detail(s, c)
        end = await subs.active_until(s, c.coach_id)
        retention = plan_links.retention_until(c, end)
        return {
            "id": d["id"], "title": d["title"], "notes": d["notes"], "start_date": d["start_date"],
            "phases": d["phases"], "weeks": d["weeks"],
            "created": fmt_date(d["created_at"]), "updated": fmt_date(d["updated_at"]),
            "has_link": bool(c.share_token), "link_url": plan_links.current_url(c, end),
            "until": fmt_date(plan_links.expires_at(c, end), True) if plan_links.alive(c, end) else None,
            "retention": fmt_date(retention, True) if retention else None,
        }

    async def cycle_list(request, s, coach, _):
        rows = await cycle_service.list_for_coach(s, coach.id)
        counts = await cycle_service.counts(s, [c.id for c in rows])
        end = await subs.active_until(s, coach.id)
        out = []
        for c in rows:
            k = counts.get(c.id, {})
            retention = plan_links.retention_until(c, end)
            out.append({
                "id": c.id, "title": c.title, "notes": c.notes or "",
                "start_date": c.start_date.isoformat() if c.start_date else None,
                "phases": k.get("phases", 0), "weeks": k.get("weeks", 0),
                "workout_weeks": k.get("workout_weeks", 0), "nutrition_weeks": k.get("nutrition_weeks", 0),
                "filled_weeks": k.get("filled_weeks", 0), "empty_weeks": k.get("empty_weeks", 0),
                "created": fmt_date(c.created_at), "updated": fmt_date(c.updated_at),
                "has_link": bool(c.share_token), "link_url": plan_links.current_url(c, end),
                "retention": fmt_date(retention, True) if retention else None,
            })
        return out

    async def cycle_create(request, s, coach, _):
        body = await json_body(request)
        async with lock_for(coach.id):
            request_id = str(body.get("request_id") or "").strip()[:64] or None
            if request_id:
                done = (await s.execute(select(TrainingCycle).where(
                    TrainingCycle.coach_id == coach.id, TrainingCycle.request_id == request_id).limit(1)
                )).scalar_one_or_none()
                if done is not None:
                    return await cycle_detail_for(s, done)
            await need_sub(s, coach)
            if body.get("copy_from") not in (None, ""):
                try:
                    source_id = int(body["copy_from"])
                except (TypeError, ValueError):
                    raise cycle_service.CycleError("چرخه‌ی مبدأ پیدا نشد.")
                if await cycle_service.get_for_coach(s, coach.id, source_id) is None:
                    raise cycle_service.CycleError("چرخه‌ی مبدأ پیدا نشد.")
                if "phases" in body or "weeks" in body:
                    c = await cycle_service.create(s, coach.id, body, cost_key="cost_cycle_copy")
                else:
                    c = await cycle_service.copy(s, coach.id, source_id, body)
            else:
                c = await cycle_service.create(s, coach.id, body)
            plan_links.touch(c)
            await cycle_service.touch_references(s, c)
            await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                         event_type="cycle.created", entity_type="cycle", entity_id=str(c.id),
                                         summary=f"چرخه‌ی «{c.title}» ساخته شد")
            return await cycle_detail_for(s, c)

    async def cycle_detail(request, s, coach, _):
        c = await owned_cycle(request, s, coach)
        if c.confirmed_at is not None:
            plan_links.touch(c)
            await cycle_service.touch_references(s, c)
        return await cycle_detail_for(s, c)

    async def cycle_edit(request, s, coach, _):
        body = await json_body(request)
        async with lock_for(coach.id):
            await need_sub(s, coach)
            c = await owned_cycle(request, s, coach)
            _, changed = await cycle_service.update(s, c, body)
            if changed:
                plan_links.touch(c)
                await cycle_service.touch_references(s, c)
                await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                             event_type="cycle.updated", entity_type="cycle", entity_id=str(c.id),
                                             summary=f"چرخه‌ی «{c.title}» ویرایش شد")
            return await cycle_detail_for(s, c)

    async def cycle_delete(request, s, coach, _):
        c = await owned_cycle(request, s, coach)
        await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                     event_type="cycle.deleted", entity_type="cycle", entity_id=str(c.id),
                                     summary=f"چرخه‌ی «{c.title}» حذف شد")
        await cycle_service.delete_cycle(s, c)
        return {}

    async def cycle_link(request, s, coach, _):
        c = await owned_cycle(request, s, coach)
        if request.method == "DELETE":
            c.share_token = None
            return {}
        await need_sub(s, coach)
        sub_ends_at = await subs.active_until(s, coach.id)
        url = plan_links.ensure(c, sub_ends_at)
        await cycle_service.touch_references(s, c)
        return {"url": url, "until": fmt_date(plan_links.expires_at(c, sub_ends_at), True)}

    async def export(request, s, coach, tg_id):
        p, kind = await owned(request, s, coach), request.match_info["kind"]
        if p.confirmed_at is not None:
            plan_links.touch(p)
        ent = await entitlement_service.for_coach(s, coach)
        if not ent.can_generate_offline_export:
            raise ps.ProgramError("خروجی آفلاین در دوره‌ی آزمایشی در دسترس نیست.")
        if ps.is_building(p):
            raise ps.ProgramError("ابتدا برنامه را تأیید و ذخیره کنید.")
        quota = await eqs.reserve(s, coach.id, kind)
        # Commit now: a parallel request must see the reservation, and no lock may be held during the upload.
        await s.commit()
        try:
            view = await ex_svc.build_view(s, storage, p, (await bot.me()).username)
            if kind == "txt":
                for text in ex_svc.build_messages(view):
                    await bot.send_message(tg_id, text, parse_mode=None)
            else:
                data = await ex_svc.build_file(kind, view)
                await bot.send_document(tg_id, BufferedInputFile(data, ex_svc.safe_filename(p.title, kind)))
            await eqs.complete(s, quota)
            await activity_service.record(s, actor_user_id=coach.user_id, target_coach_id=coach.id,
                                         event_type="export.generated", entity_type="program", entity_id=str(p.id),
                                         summary=f"خروجی {kind} ساخته شد")
        except Exception as exc:
            await s.rollback()
            await eqs.release(s, quota.id)
            if isinstance(exc, TelegramAPIError):
                raise ps.ProgramError("ارسال فایل در تلگرام ناموفق بود؛ دوباره تلاش کنید.") from exc
            raise
        return {}

    # ---------------- coach analytics ----------------
    async def analytics_overview(request, s, coach, _):
        return await analytics_service.coach_overview(s, coach.id)

    # ---------------- activity history ----------------
    async def my_activity(request, s, coach, _):
        event_type = request.query.get("type") or None
        types = [event_type] if event_type else None
        limit = min(max(int(request.query.get("limit", 50) or 50), 1), 100)
        offset = max(int(request.query.get("offset", 0) or 0), 0)
        rows = await activity_service.list_for_coach(s, coach.id, event_types=types, limit=limit, offset=offset)
        return [{"id": e.id, "type": e.event_type, "entity_type": e.entity_type,
                 "entity_id": e.entity_id, "summary": e.summary, "old": e.old_value, "new": e.new_value,
                 "created": fmt_date(e.created_at)} for e in rows]

    async def admin_activity(request, s, admin, _):
        coach_id = request.query.get("coach_id")
        event_type = request.query.get("type") or None
        types = [event_type] if event_type else None
        limit = min(max(int(request.query.get("limit", 100) or 100), 1), 200)
        offset = max(int(request.query.get("offset", 0) or 0), 0)
        if coach_id:
            rows = await activity_service.list_for_coach(s, int(coach_id), event_types=types, limit=limit, offset=offset)
        else:
            rows = await activity_service.list_admin(s, event_types=types, limit=limit, offset=offset)
        return [{"id": e.id, "type": e.event_type, "target_coach_id": e.target_coach_id,
                 "entity_type": e.entity_type, "entity_id": e.entity_id, "summary": e.summary,
                 "old": e.old_value, "new": e.new_value, "created": fmt_date(e.created_at)} for e in rows]

    # ---------------- exercises ----------------
    async def exercises(request, s, who, tg_id):
        q = request.query.get("q", "")[:60]
        group = request.query.get("group") or None
        eq = request.query.get("equipment") or None
        offset = max(int(request.query.get("offset", 0) or 0), 0)
        limit = min(max(int(request.query.get("limit", 30) or 30), 1), 60)
        rows, total = await es.search(s, group=group, query=q or None, equipment=eq, offset=offset, limit=limit)
        return {"items": [ex_summary(e) for e in rows], "total": total,
                "groups": es.MUSCLE_GROUPS, "kinds": list(es.KINDS)}

    async def exercise_detail(request, s, who, tg_id):
        e = await es.get_central(s, int(request.match_info["id"]))
        if e is None:
            raise ps.ProgramError("حرکت پیدا نشد.")
        return ex_summary(e, admin=(tg_id in settings.admin_ids))

    async def exercise_media(request, s, who, tg_id):
        e = await es.get_central(s, int(request.match_info["id"]))
        kind = request.match_info["kind"]
        if e is None or kind not in ("gif", "mp4", "image"):
            raise web.HTTPNotFound(text="not found", headers=HEAD)
        path = {"gif": e.gif_path, "mp4": e.video_path, "image": e.image_path}.get(kind)
        data = None
        if path and storage.exists(path):
            data = storage.read(path)
        elif kind == "gif" and e.gif_source_url:
            try:
                from app.services import library_service
                raw = await library_service.http_fetch(e.gif_source_url)
                if raw and es.detect_file_type(raw) == "gif" and gif.inspect(raw) is not None:
                    data = raw
            except Exception:  # noqa: BLE001
                data = None
        if not data:
            raise web.HTTPNotFound(text="not found", headers=HEAD)
        ftype = es.detect_file_type(data)
        return web.Response(body=data, content_type=MEDIA_TYPES.get(ftype, "application/octet-stream"),
                            headers=HEAD)

    # ---------------- shop / invoices ----------------
    async def shop(request, s, who, _):
        await pay.ensure_default_products(s)
        products = await pay.list_products(s, kind="credits", active_only=True)
        sub_products = await pay.list_products(s, kind="subscription", active_only=True)
        coach = who if isinstance(who, Coach) else None
        user = coach.user if coach is not None else (who if isinstance(who, User) else None)
        ref_status = None
        if user is not None:
            existing_ref = await refs.get_for_user(s, user.id)
            if existing_ref is not None and existing_ref.status in ("REWARDED", "REVERSED"):
                ref_status = existing_ref.status
        monthly_p = next((p for p in sub_products if p.plan == Plan.MONTHLY), None)
        yearly_p = next((p for p in sub_products if p.plan == Plan.YEARLY), None)
        return {
            "monthly": monthly_p.price if monthly_p else 0,
            "yearly": yearly_p.price if yearly_p else 0,
            "subscriptions": [{"id": p.id, "code": p.code, "title": p.title, "plan": p.plan.value,
                               "price": p.price, "days": subs.PLAN_DAYS.get(p.plan, 30)} for p in sub_products],
            "card": format_card(await cfg.get_value(s, "card_number") or ""),
            "card_owner": await cfg.get_value(s, "card_owner") or "",
            "credits": credit_service.PER_SUBSCRIPTION,
            "packages": [{"id": p.id, "code": p.code, "title": p.title, "credits": p.credits,
                          "price": p.price} for p in products],
            "wallet": await wallet.balance(s, coach.id) if coach else 0,
            "referral_used": ref_status in ("REWARDED", "REVERSED"),
            "buyer_referral_reward": refs.BUYER_REWARD,
            "rules": await credit_service.rules(s), "retention": cleanup_service.NOTICE,
            "referralRules": refs.RULES, "walletRules": (
                "موجودی کیف پول هنگام خرید فاکتور به‌صورت خودکار (کامل یا بخشی) کسر می‌شود. "
                "کد تخفیف، کیف پول و کد معرف با هم قابل استفاده‌اند. "
                "اگر فاکتور لغو، رد یا منقضی شود، سهم کیف پول برمی‌گردد و کد تخفیف مصرف نمی‌شود. "
                "برگشت وجه یک خرید تأییدشده هم مزایا، کد تخفیف و پاداش معرفی را به‌صورت سازگار پس می‌گیرد."),
        }

    async def checkout_quote(request, s, who, _):
        user = who if isinstance(who, User) else who.user
        body = await json_body(request)
        coach = await pay.coach_for_purchase(s, user.id)
        plan = Plan(body["plan"]) if body.get("plan") else None
        _ref_raw = str(body.get("referral_code") or "") or None
        q = await pay.quote(s, settings, coach.id, plan,
                            product_id=int(body["product_id"]) if body.get("product_id") else None,
                            use_wallet=bool(body.get("use_wallet", True)),
                            discount_code=str(body.get("discount_code") or "") or None,
                            referral_code=_ref_raw)
        if q.get("referral_code"):
            try:
                await refs.save_active_code(s, user, q["referral_code"])
            except refs.ReferralError:
                pass
        return {"price": q["price"], "credits": q["credits"], "discount_amount": q["discount_amount"],
                "discount_code": q["discount_code"], "wallet_balance": q["wallet_balance"],
                "wallet_used": q["wallet_used"], "payable": q["payable"],
                "referral": q["referral"], "referral_reward": q["referral_reward"],
                "product_kind": q["product_kind"]}

    async def my_invoices(request, s, who, _):
        user = who if isinstance(who, User) else who.user
        coach = (await s.execute(select(Coach).where(Coach.user_id == user.id))).scalar_one_or_none()
        rows = [] if coach is None else (await s.execute(
            select(Invoice).where(Invoice.coach_id == coach.id).order_by(Invoice.id.desc()).limit(30)
        )).scalars().all()
        return [inv_json(i) for i in rows]

    async def new_invoice(request, s, who, _):
        user = who if isinstance(who, User) else who.user
        body = await json_body(request)
        async with lock_for(("invoice", user.id)):
            coach = await pay.coach_for_purchase(s, user.id)
            plan = Plan(body["plan"]) if body.get("plan") else None
            inv = await pay.create_invoice(s, settings, coach.id, plan,
                                           product_id=int(body["product_id"]) if body.get("product_id") else None,
                                           use_wallet=bool(body.get("use_wallet", True)),
                                           discount_code=str(body.get("discount_code") or "") or None,
                                           referral_code=str(body.get("referral_code") or "") or None)
            await s.commit()
        return inv_json(inv) | {"card": format_card(inv.card_number or ""),
                                "card_owner": inv.card_owner or ""}

    async def cancel_invoice(request, s, who, _):
        user = who if isinstance(who, User) else who.user
        coach = await pay.coach_for_purchase(s, user.id)
        inv = await pay.cancel(s, int(request.match_info["id"]), coach_id=coach.id)
        return inv_json(inv)

    async def receipt(request, s, who, _):
        user = who if isinstance(who, User) else who.user
        coach = await pay.coach_for_purchase(s, user.id)
        inv = await pay.get_open_invoice(s, coach.id, int(request.match_info["id"]))
        if inv is None or inv.status != InvoiceStatus.PENDING:
            raise pay.PaymentError("فاکتور باز پیدا نشد یا منقضی شده است.")
        if pay.is_expired(inv):
            raise pay.PaymentError("مهلت این فاکتور تمام شده است.")
        form, path, fhash = await request.post(), None, None
        text = str(form.get("text") or "").strip()[:1000] or None
        image = form.get("image")
        raw = None
        if image is not None and getattr(image, "file", None):
            raw = image.file.read(10 * 1024 * 1024 + 1)
            if len(raw) > 10 * 1024 * 1024 or es.detect_file_type(raw) not in ("jpg", "png"):
                raise pay.PaymentError("فقط تصویر JPG یا PNG تا ۱۰MB.")
            fhash, path = pay.sha256(raw), storage.new_path("receipts", es.detect_file_type(raw))
            storage.write(path, raw)
        if not (path or text):
            raise pay.PaymentError("عکس رسید یا متن آن را بفرستید.")
        try:
            await pay.submit_receipt(s, inv, file_id=None, path=path, file_hash=fhash, text=text)
        except Exception:
            if path:
                storage.delete(path)
            raise
        # Save the receipt first, then deliver it to admins in the background.
        # The user does not wait for Telegram uploads; a delivery failure never undoes the receipt.
        await s.commit()
        task = asyncio.create_task(deliver_review(inv.id, raw))
        delivery_tasks.add(task)
        task.add_done_callback(delivery_tasks.discard)
        return {}

    # ---------------- wallet / referral ----------------
    async def wallet_info(request, s, coach, _):
        return {"balance": await wallet.balance(s, coach.id),
                "credits": await credit_service.breakdown(s, coach.id),
                "creditRules": await credit_service.rules(s),
                "creditHistory": [credit_row(e) for e in await credit_service.history(s, coach.id)],
                "transactions": [wallet_row(t) for t in await wallet.history(s, coach.id)]}

    async def referral_info(request, s, coach, _):
        code = await refs.get_or_create_code(s, coach)
        rows = await refs.list_for_coach(s, coach.id)
        names = {u.id: (u.full_name or u.username or str(u.telegram_id)) for u in (await s.execute(
            select(User).where(User.id.in_([r.referred_user_id for r in rows])))).scalars()} if rows else {}
        return {"code": code, "link": refs.referral_link(code), "qualified": await refs.qualified_count(s, coach.id),
                "rules": refs.RULES, "tiers": [{"n": 1, "amount": 100000}, {"n": 2, "amount": 150000},
                                               {"n": "3+", "amount": 200000}],
                "referrals": [{"id": r.id, "name": names.get(r.referred_user_id, "—"), "status": r.status,
                               "reward": r.reward_amount, "created": fmt_date(r.created_at),
                               "qualified": fmt_date(r.qualified_at) if r.qualified_at else None} for r in rows]}

    async def referral_apply(request, s, who, _):
        """اعتبارسنجی کد معرف بدون ثبت/پاداش؛ اعمال واقعی هنگام ساخت فاکتور خرید است."""
        user = who if isinstance(who, User) else who.user
        body = await json_body(request)
        preview = await refs.preview(s, user, str(body.get("code") or ""))
        if preview is None:
            raise refs.ReferralError("کد معرف را وارد کنید.")
        return {"valid": True, "code": preview["code"], "buyer_reward": refs.BUYER_REWARD,
                "applied": False, "note": "این کد هنگام ساخت فاکتور خرید اعمال می‌شود."}

    async def activate_referral(request, s, who, _):
        """ذخیره‌ی کد معرف به‌عنوان کد فعال حساب (سبک Supercell Creator Code)."""
        user = who if isinstance(who, User) else who.user
        body = await json_body(request)
        code = await refs.save_active_code(s, user, str(body.get("code") or ""))
        await s.flush()
        return {"ok": True, "code": code}

    async def referral_status(request, s, who, _):
        user = who if isinstance(who, User) else who.user
        ref = await refs.get_for_user(s, user.id)
        if ref is None:
            return {"status": None}
        referrer = await s.get(Coach, ref.referrer_coach_id)
        # Buyer sees the fixed buyer reward, not the referrer's tiered reward.
        return {"status": ref.status, "reward": ref.referred_reward or refs.BUYER_REWARD,
                "referrer": (referrer.display_name or referrer.user.full_name) if referrer else None}

    # ---------------- admin: payments / invoices ----------------
    async def admin_payments(request, s, admin, _):
        rows = (await s.execute(select(Invoice).where(Invoice.status == InvoiceStatus.RECEIPT_SENT)
                                .order_by(Invoice.id).limit(200))).scalars().all()
        hashes = {i.receipt_hash for i in rows if i.receipt_hash}
        seen: dict[str, list[int]] = defaultdict(list)
        if hashes:
            for iid, rhash in (await s.execute(select(Invoice.id, Invoice.receipt_hash).where(
                    Invoice.receipt_hash.in_(hashes),
                    Invoice.status.in_([InvoiceStatus.RECEIPT_SENT, InvoiceStatus.APPROVED])))).all():
                seen[rhash].append(iid)
        out = []
        for i in rows:
            others = sorted(x for x in seen.get(i.receipt_hash, []) if x != i.id) if i.receipt_hash else []
            out.append(inv_json(i) | {"duplicate_of": others[0] if others else None})
        return out

    async def admin_invoices(request, s, admin, _):
        status = request.query.get("status")
        stmt = select(Invoice).order_by(Invoice.id.desc()).limit(80)
        if status:
            try:
                stmt = select(Invoice).where(Invoice.status == InvoiceStatus(status)).order_by(Invoice.id.desc()).limit(80)
            except ValueError:
                raise ValueError("status")
        return [inv_json(i) for i in (await s.execute(stmt)).scalars().all()]

    async def admin_receipt_media(request, s, admin, _):
        inv = await s.get(Invoice, int(request.match_info["id"]))
        if inv is None or not inv.receipt_path or not storage.exists(inv.receipt_path):
            raise web.HTTPNotFound(text="receipt not found", headers=HEAD)
        ext = inv.receipt_path.rsplit(".", 1)[-1].lower()
        return web.Response(body=storage.read(inv.receipt_path),
                            content_type=MEDIA_TYPES.get(ext, "application/octet-stream"), headers=HEAD)

    async def admin_review(request, s, admin, tg_id):
        iid, act = int(request.match_info["id"]), request.match_info["act"]
        if act == "approve":
            sub = await pay.approve(s, iid, admin.id)
            inv = await s.get(Invoice, iid)
            await s.commit()
            msg = ("✅ پرداخت شما تأیید شد و بسته‌ی اعتبار به حساب شما اضافه شد." if inv.credits else
                   f"✅ پرداخت شما تأیید شد؛ اشتراک مربی شما فعال است."
                   + (f" تا {fmt_date(sub.ends_at)}." if sub else ""))
        else:
            reason = str((await json_body(request)).get("reason") or "").strip()[:300] or None
            await pay.reject(s, iid, admin.id, reason)
            inv = await s.get(Invoice, iid)
            await activity_service.record(s, actor_user_id=admin.id, target_coach_id=inv.coach_id,
                                         event_type="payment.rejected", entity_type="invoice",
                                         entity_id=str(iid), summary=f"پرداخت فاکتور #{iid} رد شد",
                                         new_value={"reason": reason})
            await s.commit()
            msg = "❌ رسید شما رد شد." + (f"\nدلیل: {reason}" if reason else "") + " سهم کیف پول (اگر بود) برگشت."
        await safe_send(bot, inv.coach.user.telegram_id, msg)
        return {}

    async def admin_reverse_invoice(request, s, admin, tg_id):
        iid = int(request.match_info["id"])
        body = await json_body(request)
        inv = await pay.reverse_invoice(s, iid, admin.id, str(body.get("reason") or "")[:300] or None)
        await activity_service.record(s, actor_user_id=admin.id, target_coach_id=inv.coach_id,
                                     event_type="payment.reversed", entity_type="invoice", entity_id=str(iid),
                                     summary=f"پرداخت فاکتور #{iid} برگشت داده شد",
                                     new_value={"reason": body.get("reason")})
        await record_audit(s, action="invoice.reversed", actor_user_id=admin.id, actor_telegram_id=tg_id,
                           target_type="invoice", target_id=iid, details={"reason": body.get("reason")})
        return inv_json(inv)

    # ---------------- admin: coaches / financial controls ----------------
    async def admin_coaches(request, s, admin, _):
        q = request.query.get("q", "")[:40]
        stmt = select(Coach).join(User, User.id == Coach.user_id).where(User.role == Role.COACH)
        if q:
            stmt = stmt.where(User.full_name.ilike(f"%{q}%") | User.username.ilike(f"%{q}%"))
        rows = (await s.execute(stmt.order_by(Coach.id.desc()).limit(50))).scalars().all()
        ids = [c.id for c in rows]
        snaps = await subs.status_map(s, rows)
        credits = await credit_service.balances(s, ids)
        wallets = await wallet.balances(s, ids)
        out = []
        for c in rows:
            snap = snaps[c.id]
            end = snap["end"]
            out.append({"id": c.id, "name": c.user.full_name or str(c.user.telegram_id),
                        "username": c.user.username or "", "tg": c.user.telegram_id,
                        "active": c.user.is_active, "until": fmt_date(end) if end else None,
                        "subscriptionActive": snap["active"],
                        "subscriptionDaysLeft": snap["days_left"],
                        "subscriptionPlan": snap["plan"],
                        "credits": credits.get(c.id, 0),
                        "wallet": wallets.get(c.id, 0),
                        "referral_code": c.referral_code})
        return out

    async def admin_coach_detail(request, s, admin, _):
        cid = int(request.match_info["id"])
        c = await s.get(Coach, cid)
        if c is None:
            raise ps.ProgramError("مربی پیدا نشد.")
        snap = await subs.status_snapshot(s, c)
        end = snap["end"]
        invoices = (await s.execute(select(Invoice).where(Invoice.coach_id == cid)
                                    .order_by(Invoice.id.desc()).limit(30))).scalars().all()
        ref_list = await refs.list_for_coach(s, cid)
        ref_names = {u.id: (u.full_name or str(u.telegram_id)) for u in (await s.execute(
            select(User).where(User.id.in_([r.referred_user_id for r in ref_list])))).scalars()} if ref_list else {}
        as_referred = await refs.get_for_user(s, c.user_id)
        code = await refs.get_or_create_code(s, c)
        return {
            "id": c.id, "name": c.user.full_name or str(c.user.telegram_id),
            "username": c.user.username or "", "tg": c.user.telegram_id, "active": c.user.is_active,
            "display_name": c.display_name, "until": fmt_date(end) if end else None,
            "subscriptionActive": snap["active"],
            "subscriptionDaysLeft": snap["days_left"],
            "subscriptionPlan": snap["plan"],
            "demoActive": snap["demo_active"],
            "demoExpiresAt": fmt_date(snap["demo_ends_at"], True) if snap["demo_ends_at"] else None,
            "demoDaysLeft": snap["demo_days_left"],
            "credits": await credit_service.breakdown(s, cid),
            "creditSummary": await credit_service.summary(s, cid),
            "creditHistory": [credit_row(e) for e in await credit_service.history(s, cid)],
            "wallet": await wallet.balance(s, cid),
            "transactions": [wallet_row(t) for t in await wallet.history(s, cid)],
            "referral_code": code,
            "referrals": [{"id": r.id, "name": ref_names.get(r.referred_user_id, "—"), "status": r.status,
                           "reward": r.reward_amount, "created": fmt_date(r.created_at)} for r in ref_list],
            "referred_by": ({"status": as_referred.status,
                              "reward": as_referred.referred_reward or refs.BUYER_REWARD}
                             if as_referred else None),
            "invoices": [inv_json(i) for i in invoices],
            "rules": await credit_service.rules(s),
        }

    async def admin_action(request, s, admin, tg_id):
        c = await s.get(Coach, int(request.match_info["id"]))
        if c is None:
            raise ps.ProgramError("مربی پیدا نشد.")
        body = await json_body(request)
        kind = str(body.get("type") or "")
        value = int(body.get("value") or 0)
        reason = clean_text(body.get("reason") or "", 200)
        if kind == "days":
            if value > 0:
                await subs.grant_days(s, c.id, min(value, 3650), Plan.MANUAL)
            else:
                await subs.reduce_time(s, c.id, -value or None)
        elif kind == "credits":
            value = max(-await credit_service.balance(s, c.id), min(value, 1000))
            if value:
                await credit_service.add(s, c.id, value, "admin", actor=admin.id)
        elif kind == "wallet":
            if not reason or len(reason) < 2:
                raise wallet.WalletError("دلیل تنظیم دستی کیف پول را بنویسید.")
            if value == 0:
                raise wallet.WalletError("مبلغ نامعتبر است.")
            await wallet.apply(s, c.id, value, "admin_adjust", description=reason, actor_user_id=admin.id)
        elif kind == "toggle":
            c.user.is_active = not c.user.is_active
        else:
            raise ValueError
        details = {"value": value}
        if reason:
            details["reason"] = reason
        await activity_service.record(s, actor_user_id=admin.id, target_coach_id=c.id,
                                     event_type=f"admin.{kind}", entity_type="coach", entity_id=str(c.id),
                                     summary=f"تنظیم ادمین {kind} روی مربی {c.id}", new_value=details)
        await record_audit(s, action=f"admin.{kind}", actor_user_id=admin.id, actor_telegram_id=tg_id,
                           target_type="coach", target_id=c.id, details=details)
        return {}

    # ---------------- admin: products ----------------
    async def admin_products(request, s, admin, tg_id):
        if request.method == "GET":
            await pay.ensure_default_products(s)
            return [{"id": p.id, "code": p.code, "kind": p.kind,
                     "plan": p.plan.value if p.plan else None, "title": p.title, "credits": p.credits,
                     "price": p.price, "active": p.active, "sort": p.sort} for p in await pay.list_products(s, active_only=False)]
        body = await json_body(request)
        kind = str(body.get("kind") or "credits")
        plan = None
        if kind == "subscription":
            raw_plan = str(body.get("plan") or "MONTHLY").upper()
            if raw_plan not in ("MONTHLY", "YEARLY"):
                raise pay.PaymentError("طرح محصول نامعتبر است.")
            plan = Plan(raw_plan)
        p = await pay.create_product(s, title=str(body.get("title") or ""), credits=int(body.get("credits") or 0),
                                     price=int(body.get("price") or 0), sort=int(body.get("sort") or 0),
                                     kind=kind, plan=plan)
        await activity_service.record(s, actor_user_id=admin.id, target_coach_id=None,
                                     event_type="product.created", entity_type="product", entity_id=str(p.id),
                                     summary=f"محصول {p.title} ایجاد شد", new_value={"title": p.title, "credits": p.credits, "price": p.price})
        await record_audit(s, action="product.created", actor_user_id=admin.id, actor_telegram_id=tg_id,
                           target_type="product", target_id=p.id,
                           details={"title": p.title, "credits": p.credits, "price": p.price, "kind": p.kind})
        return {"id": p.id, "code": p.code, "kind": p.kind, "plan": p.plan.value if p.plan else None,
                "title": p.title, "credits": p.credits, "price": p.price, "active": p.active}

    async def admin_product_edit(request, s, admin, tg_id):
        p = await s.get(Product, int(request.match_info["id"]))
        if p is None:
            raise ps.ProgramError("محصول پیدا نشد.")
        body = await json_body(request)
        fields = {k: body[k] for k in ("title", "credits", "price", "active", "sort") if k in body}
        await pay.update_product(s, p, **fields)
        await activity_service.record(s, actor_user_id=admin.id, target_coach_id=None,
                                     event_type="product.updated", entity_type="product", entity_id=str(p.id),
                                     summary=f"محصول {p.title} به‌روزرسانی شد", new_value=fields)
        await record_audit(s, action="product.updated", actor_user_id=admin.id, actor_telegram_id=tg_id,
                           target_type="product", target_id=p.id, details=fields)
        return {"id": p.id, "code": p.code, "kind": p.kind, "plan": p.plan.value if p.plan else None,
                "title": p.title, "credits": p.credits, "price": p.price, "active": p.active}

    # ---------------- admin: user management by personal code ----------------
    async def admin_user_search(request, s, admin, _):
        code = user_service.normalize_personal_code(request.query.get("code", ""))
        if not code:
            raise admin_user_service.AdminUserError("کد شخصی کاربر را وارد کنید.")
        u = await user_service.find_user_by_code(s, code)
        if u is None:
            return {"found": False, "code": code}
        return {"found": True, "user": await admin_user_service.overview(s, u)}

    async def admin_user_detail(request, s, admin, _):
        u = await s.get(User, int(request.match_info["id"]))
        if u is None:
            raise admin_user_service.AdminUserError("کاربر پیدا نشد.")
        return await admin_user_service.overview(s, u)

    async def admin_user_action(request, s, admin, tg_id):
        u = await s.get(User, int(request.match_info["id"]))
        if u is None:
            raise admin_user_service.AdminUserError("کاربر پیدا نشد.")
        if u.telegram_id in settings.admin_ids:
            raise admin_user_service.AdminUserError("حساب مدیران از این بخش قابل تغییر نیست.")
        body = await json_body(request)
        await admin_user_service.apply_action(s, u, body, actor_user_id=admin.id, actor_telegram_id=tg_id)
        await s.flush()
        return await admin_user_service.overview(s, u)

    # ---------------- admin: notification settings ----------------
    async def notification_settings(session, admin, tg_id, body=None):
        changed = {}
        if body is not None:
            for d in (d for d in cfg.DEFS.values() if d.group == "notifications"):
                if d.key not in body:
                    continue
                raw = body[d.key]
                if d.kind == "bool":
                    value = raw if isinstance(raw, bool) else str(raw).strip().lower() in ("1", "true", "on", "yes", "بله", "روشن")
                else:
                    try:
                        value = cfg.parse_value(d, "" if raw is None else str(raw))
                    except ValueError as exc:
                        raise ps.ProgramError(str(exc)) from exc
                await cfg.set_value(session, d.key, value)
                changed[d.key] = value
            if changed:
                await record_audit(session, action="notification_settings.updated", actor_user_id=admin.id,
                                   actor_telegram_id=tg_id, target_type="settings", target_id="notifications",
                                   details=changed)
                await activity_service.record(session, actor_user_id=admin.id, target_coach_id=None,
                                             event_type="settings.updated", entity_type="settings",
                                             entity_id="notifications", summary="تنظیمات اعلان‌ها به‌روزرسانی شد",
                                             new_value=changed)
        items = []
        for d in (d for d in cfg.DEFS.values() if d.group == "notifications"):
            items.append({"key": d.key, "label": d.label, "kind": d.kind, "unit": d.unit, "hint": d.hint,
                          "value": await cfg.get_value(session, d.key)})
        return {"settings": items, "stats": await notification_service.stats(session)}

    async def admin_notifications(request, s, admin, tg_id):
        body = None if request.method == "GET" else await json_body(request)
        return await notification_settings(s, admin, tg_id, body)

    # ---------------- admin: credit pricing ----------------
    async def credit_settings(session, admin, tg_id, body=None):
        changed = {}
        if body is not None:
            for d in (d for d in cfg.DEFS.values() if d.group == "credits"):
                if d.key not in body:
                    continue
                raw = body[d.key]
                try:
                    value = cfg.parse_value(d, "" if raw is None else str(raw))
                except ValueError as exc:
                    raise ps.ProgramError(str(exc)) from exc
                await cfg.set_value(session, d.key, value)
                changed[d.key] = value
            if changed:
                await record_audit(session, action="credit_pricing.updated", actor_user_id=admin.id,
                                   actor_telegram_id=tg_id, target_type="settings", target_id="credits",
                                   details=changed)
                await activity_service.record(session, actor_user_id=admin.id, target_coach_id=None,
                                             event_type="settings.updated", entity_type="settings",
                                             entity_id="credits", summary="هزینه‌های اعتباری به‌روزرسانی شد",
                                             new_value=changed)
        items = []
        for d in (d for d in cfg.DEFS.values() if d.group == "credits"):
            items.append({"key": d.key, "label": d.label, "kind": d.kind, "unit": d.unit, "hint": d.hint,
                          "min": d.lo, "max": d.hi, "value": await cfg.get_value(session, d.key)})
        return {"settings": items, "costs": await credit_service.pricing(session)}

    async def admin_credit_pricing(request, s, admin, tg_id):
        body = None if request.method == "GET" else await json_body(request)
        return await credit_settings(s, admin, tg_id, body)

    # ---------------- admin: messaging (broadcast / private) ----------------
    async def admin_messages_summary(request, s, admin, _):
        return {"users": await amsg.count_users(s)}

    async def admin_messages_user(request, s, admin, _):
        code = user_service.normalize_personal_code(request.query.get("code", ""))
        if not code:
            raise amsg.MessageError("کد شخصی کاربر را وارد کنید.")
        u = await user_service.find_user_by_code(s, code)
        if u is None:
            return {"found": False, "code": code}
        return {"found": True, "user": amsg.recipient_view(u)}

    async def admin_message_payload(request):
        """ورودی JSON یا multipart. تصویر فقط در حافظه می‌ماند و روی دیسک نوشته نمی‌شود."""
        if not (request.content_type or "").lower().startswith("multipart/"):
            body = await json_body(request)
            if not isinstance(body, dict):
                raise amsg.MessageError("ساختار درخواست نامعتبر است.")
            return body, None
        reader = await request.multipart()
        fields, image = {}, None
        while True:
            part = await reader.next()
            if part is None:
                break
            if part.name == "image":
                chunks, size = [], 0
                while True:
                    chunk = await part.read_chunk(64 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > amsg.MAX_IMAGE:
                        raise amsg.MessageError("حجم تصویر حداکثر ۸ مگابایت است.")
                    chunks.append(chunk)
                image = b"".join(chunks)
            else:
                raw = await part.read(decode=True)
                fields[part.name] = (bytes(raw).decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray))
                                     else str(raw))[:8192]
        return fields, image

    async def admin_messages_broadcast(request, s, admin, tg_id):
        body, image = await admin_message_payload(request)
        request_id = str(body.get("request_id") or "") or None
        return await amsg.broadcast(bot, s, body.get("text"), image=image, request_id=request_id,
                                    actor_user_id=admin.id, actor_telegram_id=tg_id)

    async def admin_messages_private(request, s, admin, tg_id):
        body, image = await admin_message_payload(request)
        u = None
        uid = body.get("user_id")
        if uid not in (None, ""):
            try:
                u = await s.get(User, int(uid))
            except (TypeError, ValueError):
                u = None
        if u is None and body.get("code"):
            u = await user_service.find_user_by_code(s, str(body.get("code") or ""))
        if u is None:
            raise amsg.MessageError("کاربر پیدا نشد.")
        request_id = str(body.get("request_id") or "") or None
        return await amsg.send_private(bot, s, u, body.get("text"), image=image, request_id=request_id,
                                       actor_user_id=admin.id, actor_telegram_id=tg_id)

    # ---------------- admin: dashboard overview ----------------
    async def admin_dashboard(request, s, admin, _):
        days = int(request.query.get("days", "30") or 30)
        days = max(1, min(days, 365))
        since = utcnow() - timedelta(days=days)
        since_today = utcnow().astimezone(TEHRAN).replace(
            hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc)
        since_week = utcnow() - timedelta(days=7)
        since_month = utcnow() - timedelta(days=30)
        coaches = (await s.execute(select(Coach).join(User, User.id == Coach.user_id)
                                   .where(User.role == Role.COACH))).scalars().all()
        total_coaches = len(coaches)
        paid_active = 0
        demo_active = 0
        no_access = 0
        expiring_soon = 0
        ends = {cid: as_utc(end) for cid, end in (await s.execute(
            select(subs.Subscription.coach_id, func.max(subs.Subscription.ends_at))
            .group_by(subs.Subscription.coach_id))).all()}
        for c in coaches:
            e = ends.get(c.id)
            demo = c.demo_expires_at is not None and c.demo_converted_at is None and as_utc(c.demo_expires_at) > utcnow()
            paid = (not demo) and (e is not None and e > utcnow())
            if demo:
                demo_active += 1
            elif paid:
                paid_active += 1
                if e is not None and e <= utcnow() + timedelta(days=7):
                    expiring_soon += 1
            else:
                no_access += 1
        expired_subs = 0
        for c in coaches:
            demo = c.demo_expires_at is not None and c.demo_converted_at is None and as_utc(c.demo_expires_at) > utcnow()
            end = ends.get(c.id)
            if (not demo) and end is not None and end <= utcnow():
                expired_subs += 1
        new_coaches = (await s.execute(select(func.count()).select_from(User)
                        .where(User.role == Role.COACH, User.created_at >= since))).scalar_one()
        total_plans = (await s.execute(select(func.count()).select_from(Program)
                        .where(Program.is_template.is_(False), Program.cycle_id.is_(None)))).scalar_one()
        plans_since = (await s.execute(select(func.count()).select_from(Program)
                        .where(Program.is_template.is_(False), Program.cycle_id.is_(None),
                               Program.created_at >= since))).scalar_one()
        links = (await s.execute(select(func.count()).select_from(Program)
                  .where(Program.share_token.is_not(None)))).scalar_one()
        exports = (await s.execute(select(func.count()).select_from(ExportQuota)
                    .where(ExportQuota.status == "completed"))).scalar_one()
        exports_since = (await s.execute(select(func.count()).select_from(ExportQuota)
                          .where(ExportQuota.status == "completed", ExportQuota.created_at >= since))).scalar_one()
        referrals = (await s.execute(select(func.count()).select_from(Referral)
                      .where(Referral.status == "REWARDED"))).scalar_one()
        referrals_since = (await s.execute(select(func.count()).select_from(Referral)
                            .where(Referral.status == "REWARDED", Referral.qualified_at >= since))).scalar_one()
        # Aggregate in the database: invoice history grows without limit.
        paid = and_(Invoice.status == InvoiceStatus.APPROVED, Invoice.is_simulated.is_(False))

        def _sum_if(cond, value):
            return func.coalesce(func.sum(case((cond, value), else_=0)), 0)

        agg = (await s.execute(select(
            _sum_if(Invoice.status == InvoiceStatus.RECEIPT_SENT, 1),
            _sum_if(Invoice.status == InvoiceStatus.APPROVED, 1),
            _sum_if(Invoice.status == InvoiceStatus.REJECTED, 1),
            _sum_if(paid, Invoice.amount),
            _sum_if(and_(paid, Invoice.reviewed_at >= since_today), Invoice.amount),
            _sum_if(and_(paid, Invoice.reviewed_at >= since_week), Invoice.amount),
            _sum_if(and_(paid, Invoice.reviewed_at >= since_month), Invoice.amount),
            _sum_if(and_(paid, Invoice.plan.in_((Plan.MONTHLY, Plan.YEARLY))), 1),
            _sum_if(and_(paid, Invoice.plan == Plan.CREDITS), 1),
        ))).one()
        (pending_count, approved_count, rejected_count, revenue_all, revenue_today,
         revenue_week, revenue_month, sub_sales, credit_sales) = [int(v or 0) for v in agg]
        wallet_total = await wallet.total_balances(s)
        wallet_topups = (await s.execute(select(func.count()).select_from(WalletTransaction)
                         .where(WalletTransaction.kind == "admin_adjust"))).scalar_one()
        return {
            "range_days": days,
            "users": {
                "total_coaches": total_coaches,
                "paid_active": paid_active,
                "demo_active": demo_active,
                "no_access": no_access,
                "expired_subscriptions": expired_subs,
                "expiring_soon": expiring_soon,
                "new_coaches": new_coaches,
            },
            "finance": {
                "revenue_total": revenue_all,
                "revenue_today": revenue_today,
                "revenue_week": revenue_week,
                "revenue_month": revenue_month,
                "pending_payments": pending_count,
                "confirmed_payments": approved_count,
                "rejected_payments": rejected_count,
                "wallet_total_balance": wallet_total,
                "wallet_topup_events": wallet_topups,
                "subscription_sales": sub_sales,
                "credit_package_sales": credit_sales,
            },
            "activity": {
                "plans_created": total_plans,
                "plans_created_in_range": plans_since,
                "online_links": links,
                "offline_exports": exports,
                "offline_exports_in_range": exports_since,
                "successful_referrals": referrals,
                "successful_referrals_in_range": referrals_since,
            },
        }

    # ---------------- admin: finance overview ----------------
    async def admin_finance(request, s, admin, _):
        tx = (await s.execute(select(WalletTransaction)
                              .order_by(WalletTransaction.id.desc()).limit(60))).scalars().all()
        referrals = (await s.execute(select(Referral).order_by(Referral.id.desc()).limit(60))).scalars().all()
        coach_ids = {t.coach_id for t in tx} | {r.referrer_coach_id for r in referrals}
        coaches = ({c.id: (c.user.full_name or str(c.user.telegram_id)) for c in (await s.execute(
            select(Coach).where(Coach.id.in_(coach_ids)))).scalars()} if coach_ids else {})
        users = {u.id: (u.full_name or u.username or str(u.telegram_id)) for u in (await s.execute(
            select(User).where(User.id.in_([r.referred_user_id for r in referrals])))).scalars()} if referrals else {}
        return {
            "total_wallets": await wallet.total_balances(s),
            "transactions": [wallet_row(t) | {"coach": coaches.get(t.coach_id, "—")} for t in tx],
            "referrals": [{"id": r.id, "referrer": coaches.get(r.referrer_coach_id, "—"),
                           "referred": users.get(r.referred_user_id, "—"), "code": r.code,
                           "status": r.status, "reward": r.reward_amount,
                           "created": fmt_date(r.created_at),
                           "qualified": fmt_date(r.qualified_at) if r.qualified_at else None} for r in referrals],
            "referral_tiers": [{"n": 1, "amount": 100000}, {"n": 2, "amount": 150000},
                               {"n": "3+", "amount": 200000}],
            "discounts": [discount_json(dc) for dc in await disc.list_codes(s)],
        }

    # ---------------- admin: discount codes ----------------
    def discount_json(dc: DiscountCode, reds: list | None = None):
        data = {"id": dc.id, "code": dc.code, "kind": dc.kind, "value": dc.value,
                "max_uses": dc.max_uses, "used_count": dc.used_count, "applies_to": dc.applies_to,
                "active": dc.active, "created": fmt_date(dc.created_at),
                "expires_at": fmt_date(dc.expires_at, True) if dc.expires_at else None,
                "expired": bool(dc.expires_at and as_utc(dc.expires_at) <= utcnow())}
        if reds is not None:
            data["redemptions"] = [{"invoice_id": r.invoice_id, "coach_id": r.coach_id,
                                    "amount": r.amount, "created": fmt_date(r.created_at, True)}
                                   for r in reds]
        return data

    async def admin_discounts(request, s, admin, tg_id):
        if request.method == "GET":
            out = []
            for dc in await disc.list_codes(s):
                out.append(discount_json(dc, await disc.redemptions(s, dc.id, limit=100)))
            return out
        body = await json_body(request)
        expires_at = None
        if body.get("expires_at"):
            try:
                expires_at = as_utc(__import__("datetime").datetime.fromisoformat(str(body["expires_at"])))
            except ValueError:
                raise disc.DiscountError("تاریخ انقضا نامعتبر است.")
        dc = await disc.create_code(
            s, code=str(body.get("code") or ""), kind=str(body.get("kind") or "percent"),
            value=int(body.get("value") or 0), max_uses=int(body.get("max_uses") or 0),
            expires_at=expires_at, applies_to=body.get("applies_to"),
            active=bool(body.get("active", True)), created_by_user_id=admin.id)
        await activity_service.record(s, actor_user_id=admin.id, target_coach_id=None,
                                     event_type="discount.created", entity_type="discount", entity_id=str(dc.id),
                                     summary=f"کد تخفیف {dc.code} ایجاد شد")
        await record_audit(s, action="discount.created", actor_user_id=admin.id, actor_telegram_id=tg_id,
                           target_type="discount", target_id=dc.id, details={"code": dc.code})
        return discount_json(dc, [])

    async def admin_discount_edit(request, s, admin, tg_id):
        dc = await disc.get_by_id(s, int(request.match_info["id"]))
        if dc is None:
            raise disc.DiscountError("کد تخفیف پیدا نشد.")
        body = await json_body(request)
        expires_at = "keep"
        if "expires_at" in body:
            if body.get("expires_at"):
                try:
                    expires_at = as_utc(__import__("datetime").datetime.fromisoformat(str(body["expires_at"])))
                except ValueError:
                    raise disc.DiscountError("تاریخ انقضا نامعتبر است.")
            else:
                expires_at = None
        await disc.update_code(
            s, dc, value=int(body["value"]) if body.get("value") is not None else None,
            max_uses=int(body["max_uses"]) if body.get("max_uses") is not None else None,
            expires_at=expires_at, applies_to=body.get("applies_to", "keep"),
            active=body.get("active") if "active" in body else None, actor_user_id=admin.id)
        await activity_service.record(s, actor_user_id=admin.id, target_coach_id=None,
                                     event_type="discount.updated", entity_type="discount", entity_id=str(dc.id),
                                     summary=f"کد تخفیف {dc.code} به‌روزرسانی شد")
        await record_audit(s, action="discount.updated", actor_user_id=admin.id, actor_telegram_id=tg_id,
                           target_type="discount", target_id=dc.id, details={"active": dc.active})
        return discount_json(dc, await disc.redemptions(s, dc.id, limit=100))

    # ---------------- admin: exercise library & media ----------------
    async def admin_exercises(request, s, admin, tg_id):
        if request.method == "GET":
            q = request.query.get("q", "")[:60]
            group = request.query.get("group") or None
            offset = max(int(request.query.get("offset", 0) or 0), 0)
            limit = min(max(int(request.query.get("limit", 30) or 30), 1), 60)
            rows, total = await es.search(s, group=group, query=q or None, offset=offset, limit=limit)
            return {"items": [ex_summary(e, admin=True) for e in rows], "total": total,
                    "stats": await es.stats(s), "groups": es.MUSCLE_GROUPS, "kinds": list(es.KINDS)}
        body = await json_body(request)
        ctx = await admin_ctx(s, admin, tg_id)
        ex = await es.create(s, ctx, str(body.get("name") or ""), str(body.get("group") or ""))
        return ex_summary(ex, admin=True)

    async def admin_exercise_edit(request, s, admin, tg_id):
        ctx = await admin_ctx(s, admin, tg_id)
        ex = await es.get_central(s, int(request.match_info["id"]))
        if ex is None:
            raise ps.ProgramError("حرکت پیدا نشد.")
        body = await json_body(request)
        if body.get("name"):
            await es.rename(s, ctx, ex, str(body["name"]))
        if body.get("group"):
            await es.set_group(s, ctx, ex, str(body["group"]))
        if body.get("instructions") is not None:
            await es.set_instructions(s, ctx, ex, str(body["instructions"]) or None)
        if body.get("clear_url"):
            await es.clear_kind(s, storage, ctx, ex, "url")
        elif body.get("url"):
            await es.set_url(s, ctx, ex, str(body["url"]))
        return ex_summary(ex, admin=True)

    async def admin_exercise_media(request, s, admin, tg_id):
        ctx = await admin_ctx(s, admin, tg_id)
        ex = await es.get_central(s, int(request.match_info["id"]))
        kind = request.match_info["kind"]
        if ex is None or kind not in es.KINDS:
            raise ps.ProgramError("حرکت یا نوع رسانه پیدا نشد.")
        if request.method == "DELETE":
            await es.clear_kind(s, storage, ctx, ex, kind)
            return ex_summary(ex, admin=True)
        form = await request.post()
        upload = form.get("file")
        if upload is None or not getattr(upload, "file", None) or kind not in es.FILE_KINDS:
            raise ps.ProgramError("فایل رسانه را بفرستید.")
        limit = min(int(await cfg.get_value(s, "max_upload_mb")) * 1048576, 20 * 1048576)
        if kind == "image":
            limit = min(limit, es.MAX_IMAGE_BYTES)
        raw = upload.file.read(limit + 1)
        if len(raw) > limit:
            raise es.ExerciseError(f"حجم فایل بیشتر از {limit // 1048576}MB است.")
        ftype = es.detect_file_type(raw)
        if ftype not in es.ACCEPTS[kind]:
            raise es.ExerciseError("نوع واقعی فایل برای این بخش معتبر نیست.")
        if ftype == "gif" and gif.inspect(raw) is None:
            raise es.ExerciseError("فایل GIF ناقص یا خراب است.")
        rel = storage.new_path(es.FOLDER[kind], ftype)
        storage.write(rel, raw)
        try:
            await es.set_file(s, storage, ctx, ex, kind, path=rel, file_id=None, size=len(raw))
        except Exception:
            storage.delete(rel)
            raise
        return ex_summary(ex, admin=True)

    async def admin_exercise_delete(request, s, admin, tg_id):
        ctx = await admin_ctx(s, admin, tg_id)
        ex = await es.get_central(s, int(request.match_info["id"]))
        if ex is None:
            raise ps.ProgramError("حرکت پیدا نشد.")
        res = await es.delete_exercise(s, storage, ctx, ex)
        return {"result": res}

    def static(name, kind):
        async def serve(_request):
            res = web.Response(text=(STATIC / name).read_text("utf-8"), content_type=kind, headers=HEAD)
            res.enable_compression()
            return res
        return serve

    async def font(request):
        return web.FileResponse(FONTS / request.match_info["name"], headers={
            "Cache-Control": "public, max-age=2592000, immutable", "X-Content-Type-Options": "nosniff"})

    async def logo_file(_request):
        return web.FileResponse(LOGO_FILE, headers={"Cache-Control": "public, max-age=86400",
                                                     "X-Content-Type-Options": "nosniff"})

    r = app.router
    r.add_get("/app", static("index.html", "text/html"))
    r.add_get("/app.js", static("app.js", "application/javascript"))
    r.add_get("/app.css", static("app.css", "text/css"))
    r.add_get("/logo.png", logo_file)
    r.add_get(r"/fonts/{name:Vazirmatn-(?:Regular|Bold)\.ttf}", font)
    # identity/profile
    r.add_get("/api/me", api(me, "any"))
    r.add_post("/api/profile", api(profile, "coach"))
    r.add_route("*", "/api/profile/logo", api(profile_logo, "coach"))
    # shared food database for the nutrition planner
    r.add_get("/api/foods", api(food_search, "coach"))
    # reusable plan templates
    r.add_get("/api/templates", api(templates, "coach"))
    r.add_post("/api/templates", api(templates, "coach"))
    r.add_get(r"/api/templates/{id:\d+}", api(template_detail, "coach"))
    r.add_delete(r"/api/templates/{id:\d+}", api(template_detail, "coach"))
    # plans
    r.add_get("/api/plans", api(plan_list, "coach"))
    r.add_post("/api/plans", api(create_plan, "coach"))
    r.add_get(r"/api/plans/{id:\d+}", api(plan_detail, "coach"))
    r.add_put(r"/api/plans/{id:\d+}", api(edit_plan, "coach"))
    r.add_delete(r"/api/plans/{id:\d+}", api(delete_plan, "coach"))
    r.add_route("*", r"/api/plans/{id:\d+}/link", api(link, "coach"))
    # training cycles (separate professional workflow)
    r.add_get("/api/cycles", api(cycle_list, "coach"))
    r.add_post("/api/cycles", api(cycle_create, "coach"))
    r.add_get(r"/api/cycles/{id:\d+}", api(cycle_detail, "coach"))
    r.add_put(r"/api/cycles/{id:\d+}", api(cycle_edit, "coach"))
    r.add_delete(r"/api/cycles/{id:\d+}", api(cycle_delete, "coach"))
    r.add_route("*", r"/api/cycles/{id:\d+}/link", api(cycle_link, "coach"))
    r.add_post(r"/api/plans/{id:\d+}/{kind:pdf|xlsx|txt}", api(export, "coach"))
    # exercises (coach + admin preview)
    r.add_get("/api/exercises", api(exercises, "member"))
    r.add_get(r"/api/exercises/{id:\d+}", api(exercise_detail, "member"))
    r.add_get(r"/api/exercises/{id:\d+}/media/{kind:gif|mp4|image}", api(exercise_media, "member"))
    # shop / invoices
    r.add_get("/api/shop", api(shop, "any"))
    r.add_get("/api/invoices", api(my_invoices, "buyer"))
    r.add_post("/api/invoices", api(new_invoice, "buyer"))
    r.add_post("/api/checkout/quote", api(checkout_quote, "buyer"))
    r.add_post(r"/api/invoices/{id:\d+}/cancel", api(cancel_invoice, "buyer"))
    r.add_post(r"/api/invoices/{id:\d+}/receipt", api(receipt, "buyer"))
    # wallet / referral
    r.add_get("/api/wallet", api(wallet_info, "coach"))
    r.add_get("/api/analytics", api(analytics_overview, "coach"))
    r.add_get("/api/activity", api(my_activity, "coach"))
    r.add_get("/api/referral", api(referral_info, "coach"))
    r.add_get("/api/referral/status", api(referral_status, "any"))
    r.add_post("/api/referral/apply", api(referral_apply, "any"))
    r.add_post("/api/referral/activate", api(activate_referral, "any"))
    # admin
    r.add_get("/api/admin/payments", api(admin_payments, "admin"))
    r.add_get("/api/admin/invoices", api(admin_invoices, "admin"))
    r.add_get(r"/api/admin/invoices/{id:\d+}/receipt", api(admin_receipt_media, "admin"))
    r.add_post(r"/api/admin/payments/{id:\d+}/{act:approve|reject}", api(admin_review, "admin"))
    r.add_post(r"/api/admin/invoices/{id:\d+}/reverse", api(admin_reverse_invoice, "admin"))
    r.add_get("/api/admin/users", api(admin_user_search, "admin"))
    r.add_get(r"/api/admin/users/{id:\d+}", api(admin_user_detail, "admin"))
    r.add_post(r"/api/admin/users/{id:\d+}", api(admin_user_action, "admin"))
    r.add_get("/api/admin/messages", api(admin_messages_summary, "admin"))
    r.add_get("/api/admin/messages/user", api(admin_messages_user, "admin"))
    r.add_post("/api/admin/messages/broadcast", api(admin_messages_broadcast, "admin"))
    r.add_post("/api/admin/messages/private", api(admin_messages_private, "admin"))
    r.add_get("/api/admin/coaches", api(admin_coaches, "admin"))
    r.add_get(r"/api/admin/coaches/{id:\d+}", api(admin_coach_detail, "admin"))
    r.add_post(r"/api/admin/coaches/{id:\d+}", api(admin_action, "admin"))
    r.add_get("/api/admin/products", api(admin_products, "admin"))
    r.add_post("/api/admin/products", api(admin_products, "admin"))
    r.add_put(r"/api/admin/products/{id:\d+}", api(admin_product_edit, "admin"))
    r.add_get("/api/admin/dashboard", api(admin_dashboard, "admin"))
    r.add_route("*", "/api/admin/notifications", api(admin_notifications, "admin"))
    r.add_route("*", "/api/admin/credit-pricing", api(admin_credit_pricing, "admin"))
    r.add_get("/api/admin/finance", api(admin_finance, "admin"))
    r.add_get("/api/admin/activity", api(admin_activity, "admin"))
    r.add_get("/api/admin/discounts", api(admin_discounts, "admin"))
    r.add_post("/api/admin/discounts", api(admin_discounts, "admin"))
    r.add_put(r"/api/admin/discounts/{id:\d+}", api(admin_discount_edit, "admin"))
    r.add_get("/api/admin/exercises", api(admin_exercises, "admin"))
    r.add_post("/api/admin/exercises", api(admin_exercises, "admin"))
    r.add_put(r"/api/admin/exercises/{id:\d+}", api(admin_exercise_edit, "admin"))
    r.add_delete(r"/api/admin/exercises/{id:\d+}", api(admin_exercise_delete, "admin"))
    r.add_route("*", r"/api/admin/exercises/{id:\d+}/media/{kind:gif|mp4|image}", api(admin_exercise_media, "admin"))
