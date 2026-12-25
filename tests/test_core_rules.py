"""چند آزمون متمرکز روی قواعد حیاتی کسب‌وکار (بدون زیرساخت تلگرام)."""
import pytest

from app.database.models import (
    CodeKind, Coach, InvoiceStatus, Plan, Role, User,
)
from app.services import code_service as cs, payment_service as pay, program_service as ps, subscription_service as subs
from app.services import exercise_service as es, export_service as exp
from app.services.storage import LocalStorage
from tests.conftest import make_settings

ADMINS = frozenset({1001})


async def mk_user(s, tg, role=None):
    u = User(telegram_id=tg, role=role, full_name=f"u{tg}")
    s.add(u)
    await s.flush()
    return u


async def mk_coach(s, tg=2002):
    u = await mk_user(s, tg, Role.COACH)
    c = Coach(user_id=u.id)
    s.add(c)
    await s.flush()
    return u, c


async def test_codes_single_use_and_revocable(session):
    admin = await mk_user(session, 1001, Role.ADMIN)
    code = await cs.create_code(session, kind=CodeKind.COACH_ACTIVATION, created_by_user_id=admin.id)
    u1, u2 = await mk_user(session, 11), await mk_user(session, 12)
    role, _ = await cs.redeem(session, u1, code, admin_ids=ADMINS)
    assert role == Role.COACH
    with pytest.raises(cs.CodeError, match="استفاده"):
        await cs.redeem(session, u2, code, admin_ids=ADMINS)
    code2 = await cs.create_code(session, kind=CodeKind.COACH_ACTIVATION, created_by_user_id=admin.id)
    row = (await cs.list_codes(session, kind=CodeKind.COACH_ACTIVATION))[0][0]
    assert await cs.revoke_code(session, row.id, admin.id)
    with pytest.raises(cs.CodeError, match="باطل"):
        await cs.redeem(session, u2, code2, admin_ids=ADMINS)


async def test_athlete_invite_links_to_coach_and_bad_codes_lock_out(session):
    cu, coach = await mk_coach(session)
    inv = await cs.create_code(session, kind=CodeKind.ATHLETE_INVITE, created_by_user_id=cu.id, coach_id=coach.id)
    a = await mk_user(session, 33)
    role, coach_id = await cs.redeem(session, a, inv, admin_ids=ADMINS)
    assert (role, coach_id) == (Role.ATHLETE, coach.id)
    attacker = await mk_user(session, 44)
    for _ in range(cs.MAX_FAILS):
        with pytest.raises(cs.CodeError):
            await cs.redeem(session, attacker, "C" + "A" * 16, admin_ids=ADMINS)
    with pytest.raises(cs.CodeError, match="تلاش ناموفق"):
        await cs.redeem(session, attacker, "C" + "A" * 16, admin_ids=ADMINS)


async def test_payment_double_approval_blocked_and_subscription_extends(session):
    settings = make_settings()
    admin = await mk_user(session, 1001, Role.ADMIN)
    _, coach = await mk_coach(session)
    assert not await subs.is_active(session, coach.id)
    inv = await pay.create_invoice(session, settings, coach.id, Plan.MONTHLY)
    await pay.submit_receipt(session, inv, file_id="f", path=None, file_hash="h")
    sub = await pay.approve(session, inv.id, admin.id)
    with pytest.raises(pay.PaymentError):
        await pay.approve(session, inv.id, admin.id)  # تأیید دوباره ممکن نیست
    assert await subs.is_active(session, coach.id)
    # تمدید زودهنگام: از پایان اشتراک فعلی ادامه می‌یابد، نه از امروز
    inv2 = await pay.create_invoice(session, settings, coach.id, Plan.YEARLY)
    await pay.submit_receipt(session, inv2, file_id="f2", path=None, file_hash="h2")
    sub2 = await pay.approve(session, inv2.id, admin.id)
    assert sub2.starts_at.replace(tzinfo=None) == sub.ends_at.replace(tzinfo=None)


async def test_expired_invoice_rejects_receipt_and_missing_card_blocks_invoice(session):
    from datetime import timedelta
    from app.utils.dates import utcnow
    from app.services import settings_service as cfg
    _, coach = await mk_coach(session)
    await cfg.set_value(session, "card_number", "")
    with pytest.raises(pay.PaymentError):
        await pay.create_invoice(session, make_settings(), coach.id, Plan.MONTHLY)  # کارت تنظیم نشده
    await cfg.set_value(session, "card_number", "6037997000000000")
    inv = await pay.create_invoice(session, make_settings(), coach.id, Plan.MONTHLY)
    inv.expires_at = utcnow() - timedelta(minutes=1)
    await session.flush()
    with pytest.raises(pay.PaymentError):
        await pay.submit_receipt(session, inv, file_id="f", path=None, file_hash=None)
    assert [i.status for i in await pay.expire_stale(session)] == [InvoiceStatus.EXPIRED]


def _ctx(user, role):
    from app.security.authorization import AuthContext
    return AuthContext(telegram_id=user.telegram_id, user_id=user.id, role=role)


async def mk_ex(session, name="اسکات", group="پا", **kw):
    from app.database.models import Exercise
    ex = Exercise(coach_id=None, name=name, muscle_group=group, **kw)
    session.add(ex)
    await session.flush()
    return ex


async def mk_athlete_of(session, coach, tg=55):
    from app.database.models import Athlete, CoachAthlete
    au = await mk_user(session, tg, Role.ATHLETE)
    ath = Athlete(user_id=au.id)
    session.add(ath)
    await session.flush()
    session.add(CoachAthlete(coach_id=coach.id, athlete_id=ath.id))
    await session.flush()
    return ath


async def test_flat_program_details_are_optional_and_free_text_is_exact(session, tmp_path):
    _, coach = await mk_coach(session)
    from app.services import credit_service
    await credit_service.add(session, coach.id, 5, "admin")
    a, b, c = await mk_ex(session, "الف"), await mk_ex(session, "ب"), await mk_ex(session, "ج")
    p = await ps.create_draft(session, coach.id, None)
    for ex in (a, b, c):
        assert await ps.toggle_exercise(session, p, ex) is True
    assert [i.exercise_name for i in p.items] == ["الف", "ب", "ج"]
    assert all(i.sets is None and i.reps is None and i.rest_seconds is None and i.notes is None for i in p.items)
    raw = "  4x15   عجیب‌وغریب 💪  "
    await ps.update_item(session, p, p.items[0].id, notes=raw)
    assert p.items[0].notes == raw.strip()          # بدون تفسیر یا بازنویسی (فقط trim حاشیه)
    assert await ps.toggle_exercise(session, p, b) is False  # ضربه‌ی دوباره = حذف
    assert [i.position for i in p.items] == [1, 2]
    assert await ps.move_item(session, p, p.items[1].id, -1) is True
    assert [i.exercise_name for i in p.items] == ["ج", "الف"]
    assert await ps.move_item(session, p, p.items[0].id, -1) is False
    assert ps.is_building(p)
    with pytest.raises(ps.ProgramError):
        await ps.complete(session, p)            # هنوز بی‌نام
    await ps.set_title(session, p, "حجم")
    await ps.complete(session, p)                # «تأیید و ذخیره»؛ فقط ذخیره است، خروجی‌ای ساخته نمی‌شود
    assert p.status.value == "ACTIVE" and p.athlete_id is None
    assert not ps.is_building(p) and p.confirmed_at is not None
    view = await exp.build_view(session, LocalStorage(tmp_path), p)
    assert exp.build_pdf(view).startswith(b"%PDF") and exp.build_xlsx(view)[:2] == b"PK"
    txt = "\n".join(exp.build_messages(view))
    assert "عجیب‌وغریب" in txt and "None" not in txt and "🔁" not in txt and "⏱" not in txt  # فیلد خالی = بدون جایگزین ساختگی


async def test_standalone_cannot_publish_and_athlete_linked_can(session):
    _, coach = await mk_coach(session)
    from app.services import credit_service
    await credit_service.add(session, coach.id, 5, "admin")
    ex = await mk_ex(session)
    solo = await ps.create_draft(session, coach.id, None, "مستقل")
    await ps.add_exercise(session, solo, ex)
    await ps.complete(session, solo)
    with pytest.raises(ps.ProgramError):
        await ps.publish(session, solo)
    ath = await mk_athlete_of(session, coach)

    async def make(title):
        p = await ps.create_draft(session, coach.id, ath.id, title)
        await ps.add_exercise(session, p, ex)
        with pytest.raises(ps.ProgramError):
            await ps.publish(session, p)         # بدون «تأیید و ذخیره» منتشر نمی‌شود
        await ps.complete(session, p)
        assert p.status.value == "DRAFT"         # برنامه‌ی ورزشکار تا انتشار پیش‌نویس می‌ماند
        await ps.publish(session, p)
        return p

    p1, p2 = await make("اول"), await make("دوم")
    assert p1.status.value == "ARCHIVED" and p2.status.value == "ACTIVE"
    rows, total = await ps.list_for_coach(session, coach.id, standalone=True)
    assert total == 1 and rows[0].id == solo.id
    # ورزشکار فقط برنامه‌ی منتشرشده‌ی خودش را می‌بیند
    assert await ps.get_for_athlete(session, ath.id, p2.id) is p2
    assert await ps.get_for_athlete(session, ath.id, solo.id) is None
    log = await ps.log_workout(session, ath.id, p2)
    assert log.day_id is None and log.day_title == "دوم"


async def test_athlete_linked_program_requires_own_athlete(session):
    _, coach_a = await mk_coach(session, 2002)
    _, coach_b = await mk_coach(session, 2003)
    ath = await mk_athlete_of(session, coach_b, 66)
    with pytest.raises(ps.ProgramError):
        await ps.create_draft(session, coach_a.id, ath.id, "x")  # ورزشکار مربی دیگر
    with pytest.raises(ps.ProgramError):
        await ps.start_draft(session, coach_a.id, ath.id)
    p = await ps.create_draft(session, coach_b.id, ath.id, "ok")
    assert p.athlete_id == ath.id


async def test_start_draft_reuses_empty_draft_and_hides_it_from_list(session):
    _, coach = await mk_coach(session)
    d1 = await ps.start_draft(session, coach.id, None)
    await ps.set_title(session, d1, "عنوان اول")      # نام اول پرسیده می‌شود، هنوز بدون حرکت
    d2 = await ps.start_draft(session, coach.id, None)
    assert d1.id == d2.id
    _, total = await ps.list_for_coach(session, coach.id)
    assert total == 0


async def test_only_admin_can_change_library_and_coach_sees_only_central(session, tmp_path):
    from app.security.authorization import PermissionDenied
    admin = await mk_user(session, 1001, Role.ADMIN)
    cu, coach = await mk_coach(session)
    store = LocalStorage(tmp_path)
    ex = await mk_ex(session)
    coach_ctx, admin_ctx = _ctx(cu, Role.COACH), _ctx(admin, Role.ADMIN)
    calls = [
        es.create(session, coach_ctx, "حرکت", "پا"),
        es.rename(session, coach_ctx, ex, "نام"),
        es.set_url(session, coach_ctx, ex, "https://x.test/v"),
        es.set_file(session, store, coach_ctx, ex, "gif", path="a.gif", file_id=None, size=1),
        es.clear_kind(session, store, coach_ctx, ex, "gif"),
        es.delete_exercise(session, store, coach_ctx, ex),
    ]
    for c in calls:
        with pytest.raises(PermissionDenied):
            await c
    # حرکت اختصاصیِ قدیمی مربی در کتابخانه‌ی مرکزی دیده نمی‌شود و به برنامه اضافه نمی‌شود
    from app.database.models import Exercise
    legacy = Exercise(coach_id=coach.id, name="قدیمی", muscle_group="پا")
    session.add(legacy)
    await session.flush()
    rows, _ = await es.search(session)
    assert legacy.id not in [r.id for r in rows]
    p = await ps.create_draft(session, coach.id, None)
    with pytest.raises(ps.ProgramError):
        await ps.add_exercise(session, p, legacy)
    await es.adopt(session, admin_ctx, legacy)
    rows, _ = await es.search(session)
    assert legacy.id in [r.id for r in rows]


async def test_gif_and_video_url_coexist_replace_and_remove(session, tmp_path):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx, store = _ctx(admin, Role.ADMIN), LocalStorage(tmp_path)
    ex = await mk_ex(session)
    rel = store.new_path("exercises/gifs", "gif")
    store.write(rel, b"GIF89a")
    await es.set_file(session, store, ctx, ex, "gif", path=rel, file_id="F1", size=6)
    await es.set_url(session, ctx, ex, "https://x.test/a")
    assert ex.has_gif and ex.has_video_url and not ex.has_mp4
    await es.set_url(session, ctx, ex, "https://x.test/b")           # جایگزینی لینک؛ GIF سالم
    assert ex.video_url.endswith("/b") and ex.has_gif and store.exists(rel)
    await es.clear_kind(session, store, ctx, ex, "url")              # حذف لینک؛ GIF سالم
    assert not ex.has_video_url and ex.has_gif
    rel2 = store.new_path("exercises/gifs", "gif")
    store.write(rel2, b"GIF89b")
    await es.set_file(session, store, ctx, ex, "gif", path=rel2, file_id=None, size=6)
    await session.commit()   # فایل قبلی فقط پس از ثبت قطعی تراکنش پاک می‌شود
    assert not store.exists(rel) and store.exists(rel2)               # فایل قبلی آزاد شد
    for bad in ("javascript:alert(1)", "ftp://x.test/v", "http://", "https://a b.test"):
        with pytest.raises(es.ExerciseError):
            await es.set_url(session, ctx, ex, bad)
    st = await es.stats(session)
    assert st["total"] == 1 and st["no_gif"] == 0 and st["no_url"] == 1
    await ps_delete_used(session, store, ctx, ex)


async def ps_delete_used(session, store, ctx, ex):
    _, coach = await mk_coach(session, 3003)
    p = await ps.create_draft(session, coach.id, None, "x")
    await ps.add_exercise(session, p, ex)
    assert await es.delete_exercise(session, store, ctx, ex) == "archived"   # استفاده‌شده: بایگانی، نه حذف
    assert store.exists(ex.gif_path) and p.items[0].exercise_name == ex.name   # تاریخچه و رسانه سالم


def test_detect_file_type_uses_real_content():
    assert es.detect_file_type(b"GIF89a....") == "gif"
    assert es.detect_file_type(b"\x00\x00\x00\x18ftypmp42....") == "mp4"
    assert es.detect_file_type(b"\xff\xd8\xff\xe0JFIF") == "jpg"
    assert es.detect_file_type(b"\x89PNG\r\n\x1a\n....") == "png"
    assert es.detect_file_type(b"<html>not media</html>") is None
    assert es.ACCEPTS["image"] == {"jpg", "png"} and "png" not in es.ACCEPTS["gif"]


async def test_all_four_media_types_are_independent(session, tmp_path):
    admin = await mk_user(session, 1001, Role.ADMIN)
    ctx, store = _ctx(admin, Role.ADMIN), LocalStorage(tmp_path)
    ex = await mk_ex(session)
    assert not ex.has_media and es.media_badges(ex) == ""
    for kind, ext, size in (("gif", "gif", 6), ("image", "png", 8), ("mp4", "mp4", 9)):
        rel = store.new_path(es.FOLDER[kind], ext)
        store.write(rel, b"x" * size)
        await es.set_file(session, store, ctx, ex, kind, path=rel, file_id=None, size=size)
    await es.set_url(session, ctx, ex, "https://x.test/v")
    assert [es.has_kind(ex, k) for k in es.KINDS] == [True] * 4
    assert es.media_badges(ex) == "🎞🖼🎬👁"
    old_img = ex.image_path
    rel = store.new_path(es.FOLDER["image"], "jpg")
    store.write(rel, b"y" * 3)
    await es.set_file(session, store, ctx, ex, "image", path=rel, file_id="P1", size=3)   # جایگزینی تصویر
    await session.commit()   # فایل قبلی فقط پس از ثبت قطعی تراکنش پاک می‌شود
    assert not store.exists(old_img) and ex.image_size == 3
    assert ex.has_gif and ex.has_mp4 and ex.has_video_url                                  # بقیه دست‌نخورده
    await es.clear_kind(session, store, ctx, ex, "image")                                  # حذف فقط تصویر
    assert not ex.has_image and ex.has_gif and ex.has_mp4 and ex.has_video_url
    st = await es.stats(session)
    assert st["no_image"] == 1 and st["no_gif"] == 0
    assert (await es.next_missing(session, "image")).id == ex.id
    assert await es.next_missing(session, "gif") is None
    # مربی هیچ‌کدام را نمی‌تواند تغییر دهد
    from app.security.authorization import PermissionDenied
    cu, _ = await mk_coach(session, 4004)
    with pytest.raises(PermissionDenied):
        await es.set_file(session, store, _ctx(cu, Role.COACH), ex, "image", path="a.png", file_id=None, size=1)
    with pytest.raises(PermissionDenied):
        await es.clear_kind(session, store, _ctx(cu, Role.COACH), ex, "image")
