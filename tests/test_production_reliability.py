"""Production reliability: cleanup query, admin paging, concurrency, migration recovery."""
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from aiohttp.test_utils import TestClient, TestServer
from sqlalchemy import func, select

import app.database.models  # noqa: F401
from app.bot.setup import create_bot
from app.database import migration_guard as guard
from app.database.base import Base
from app.database.connection import create_engine, create_session_factory
from app.database.models import (
    Coach, Exercise, Invoice, InvoiceStatus, Plan, Program, ProgramStatus, Role, Subscription, User,
)
from app.handlers.admin.dashboard import _coach_list
from app.main import _alembic_upgrade
from app.public_web import create_app
from app.services import cleanup_service, credit_service, payment_service as pay, subscription_service as subs
from app.services import wallet_service as wallet
from app.services.storage import LocalStorage
from app.utils.dates import utcnow
from tests.conftest import ADMIN_TG_ID, COACH_TG_ID, FakeTelegramSession, make_settings
from tests.test_webapp_api import auth

ROOT = Path(__file__).resolve().parents[1]
SETTINGS = make_settings()


async def _file_db(tmp_path, name="reliability.db"):
    eng = create_engine(f"sqlite+aiosqlite:///{tmp_path / name}")
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return eng


async def _seed_coach(sf, tg=2002):
    async with sf() as s:
        u = User(telegram_id=tg, role=Role.COACH, full_name="C")
        s.add(u)
        await s.flush()
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        await s.commit()
        return u.id, c.id


# ---------------- cleanup query ----------------
async def test_purge_plans_queries_only_expired_candidates(session):
    now = utcnow()

    async def coach(tg):
        u = User(telegram_id=tg, role=Role.COACH, full_name="C")
        session.add(u)
        await session.flush()
        c = Coach(user_id=u.id)
        session.add(c)
        await session.flush()
        return c

    def plan(c, title, *, created_days, active_days):
        return Program(coach_id=c.id, title=title, status=ProgramStatus.ACTIVE,
                       confirmed_at=now, created_at=now - timedelta(days=created_days),
                       share_active_at=(now - timedelta(days=active_days)) if active_days is not None else None)

    no_sub = await coach(1)
    active_sub = await coach(2)
    in_grace = await coach(3)
    after_grace = await coach(4)
    session.add_all([
        Subscription(coach_id=active_sub.id, plan=Plan.MONTHLY, starts_at=now - timedelta(days=5),
                     ends_at=now + timedelta(days=25)),
        Subscription(coach_id=in_grace.id, plan=Plan.MONTHLY, starts_at=now - timedelta(days=25),
                     ends_at=now - timedelta(days=3)),
        Subscription(coach_id=after_grace.id, plan=Plan.MONTHLY, starts_at=now - timedelta(days=40),
                     ends_at=now - timedelta(days=8)),
    ])
    idle_no_sub = plan(no_sub, "idle-no-sub", created_days=11, active_days=None)
    fresh_no_sub = plan(no_sub, "fresh-no-sub", created_days=2, active_days=None)
    idle_active = plan(active_sub, "idle-active", created_days=15, active_days=11)
    fresh_active = plan(active_sub, "fresh-active", created_days=30, active_days=5)
    grace_plan = plan(in_grace, "grace", created_days=40, active_days=20)
    gone_plan = plan(after_grace, "gone", created_days=40, active_days=20)
    session.add_all([idle_no_sub, fresh_no_sub, idle_active, fresh_active, grace_plan, gone_plan])
    await session.flush()

    assert await cleanup_service.purge_plans(session, now) == 3
    remaining = {p.title for p in (await session.execute(select(Program))).scalars()}
    assert remaining == {"fresh-no-sub", "fresh-active", "grace"}


# ---------------- admin pagination ----------------
async def test_admin_coach_list_filters_and_paginates_in_database(session):
    now = utcnow()
    for i in range(12):
        u = User(telegram_id=5000 + i, role=Role.COACH, full_name=f"C{i}")
        session.add(u)
        await session.flush()
        c = Coach(user_id=u.id)
        session.add(c)
        await session.flush()
        # Every third coach has no subscription; others end in 30 days.
        if i % 3 != 0:
            session.add(Subscription(coach_id=c.id, plan=Plan.MANUAL, starts_at=now,
                                     ends_at=now + timedelta(days=30)))
    await session.flush()

    page0, total = await _coach_list(session, 0)
    page1, total1 = await _coach_list(session, 1)
    assert total == total1 == 12 and len(page0) == 8 and len(page1) == 4
    ids = [c.id for c, _, _ in page0] + [c.id for c, _, _ in page1]
    assert len(set(ids)) == 12

    issues, issue_total = await _coach_list(session, 0, only_sub_issue=True)
    assert issue_total == 4    # only the coaches without a subscription
    assert all(not active for _, _, active in issues)


# ---------------- concurrency across sessions ----------------
async def test_two_sessions_cannot_overdraw_wallet(tmp_path):
    eng = await _file_db(tmp_path)
    sf = create_session_factory(eng)
    try:
        _, cid = await _seed_coach(sf)
        async with sf() as s:
            await wallet.apply(s, cid, 100, "admin_adjust", ref="seed")
            await s.commit()
        async with sf() as s1:
            await wallet.apply(s1, cid, -60, "purchase", ref="debit-1")
            await s1.commit()
        async with sf() as s2:
            with pytest.raises(wallet.WalletError):
                await wallet.apply(s2, cid, -60, "purchase", ref="debit-2")
            await s2.rollback()
        async with sf() as s:
            assert await wallet.balance(s, cid) == 40
    finally:
        await eng.dispose()


async def test_duplicate_approve_and_receipt_are_rejected_across_sessions(tmp_path):
    eng = await _file_db(tmp_path)
    sf = create_session_factory(eng)
    try:
        _, cid = await _seed_coach(sf)
        async with sf() as s:
            admin = User(telegram_id=ADMIN_TG_ID, role=Role.ADMIN, full_name="A")
            s.add(admin)
            await s.flush()
            inv = Invoice(coach_id=cid, plan=Plan.MONTHLY, amount=1000, status=InvoiceStatus.RECEIPT_SENT,
                          expires_at=utcnow() + timedelta(hours=1), original_amount=1000, wallet_used=0,
                          credits=0, receipt_hash="dup-hash", reviewed_by_user_id=admin.id)
            pending = Invoice(coach_id=cid, plan=Plan.MONTHLY, amount=1000, status=InvoiceStatus.PENDING,
                              expires_at=utcnow() + timedelta(hours=1), original_amount=1000, wallet_used=0,
                              credits=0)
            s.add_all([inv, pending])
            await s.commit()
            admin_id, inv_id, pending_id = admin.id, inv.id, pending.id

        async with sf() as s1:
            await pay.approve(s1, inv_id, admin_id)
            await s1.commit()
        async with sf() as s2:
            with pytest.raises(pay.PaymentError):
                await pay.approve(s2, inv_id, admin_id)
            await s2.rollback()

        async with sf() as s1:
            p = await s1.get(Invoice, pending_id)
            await pay.submit_receipt(s1, p, file_id="f1", path=None, file_hash="receipt-hash")
            await s1.commit()
        async with sf() as s2:
            p = await s2.get(Invoice, pending_id)
            with pytest.raises(pay.PaymentError):
                await pay.submit_receipt(s2, p, file_id="f2", path=None, file_hash="receipt-hash")
            await s2.rollback()

        async with sf() as s:
            subs_count = await s.scalar(select(func.count()).select_from(Subscription)
                                        .where(Subscription.invoice_id == inv_id))
            assert subs_count == 1
            assert (await s.get(Invoice, pending_id)).receipt_file_id == "f1"
    finally:
        await eng.dispose()


async def test_reverse_elapsed_subscription_never_makes_negative_credits(session):
    admin = User(telegram_id=ADMIN_TG_ID, role=Role.ADMIN, full_name="A")
    user = User(telegram_id=COACH_TG_ID, role=Role.COACH, full_name="C")
    session.add_all([admin, user])
    await session.flush()
    coach = Coach(user_id=user.id)
    session.add(coach)
    await session.flush()
    inv = Invoice(coach_id=coach.id, plan=Plan.MONTHLY, amount=1000, status=InvoiceStatus.APPROVED,
                  expires_at=utcnow() + timedelta(hours=1), original_amount=1000, wallet_used=0,
                  credits=0, reviewed_at=utcnow())
    session.add(inv)
    await session.flush()
    sub = await subs.grant_days(session, coach.id, 30, Plan.MONTHLY, invoice_id=inv.id)
    sub.ends_at = utcnow() - timedelta(days=1)   # subscription already elapsed
    await session.flush()
    from app.services import credit_service
    assert await credit_service.balance(session, coach.id) == credit_service.PER_SUBSCRIPTION

    await pay.reverse_invoice(session, inv.id, admin.id, "elapsed")
    assert await credit_service.balance(session, coach.id) == 0
    assert (await session.get(Subscription, sub.id)).ends_at <= utcnow()


# ---------------- migration safety ----------------
def test_migration_lock_releases_after_failure():
    url = "sqlite+aiosqlite:///unused-failure-lock.db"
    with pytest.raises(RuntimeError):
        with guard.migration_lock(url):
            raise RuntimeError("boom")
    with guard.migration_lock(url, wait_seconds=0.2):
        pass


def test_startup_upgrade_repeats_without_new_backups(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    db = tmp_path / "restart.db"
    url = f"sqlite+aiosqlite:///{db}"
    monkeypatch.setenv("DATABASE_URL", url)
    _alembic_upgrade(url, backup_dir=tmp_path / "backups")
    _alembic_upgrade(url, backup_dir=tmp_path / "backups")   # restart at head: no work, no backup
    assert not (tmp_path / "backups").exists()

    db2 = tmp_path / "upgrade.db"
    url2 = f"sqlite+aiosqlite:///{db2}"
    monkeypatch.setenv("DATABASE_URL", url2)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "database" / "migrations"))
    command.upgrade(cfg, "p9f3a4b16c58")
    _alembic_upgrade(url2, backup_dir=tmp_path / "backups2")
    _alembic_upgrade(url2, backup_dir=tmp_path / "backups2")
    assert len(list((tmp_path / "backups2").glob("db-before-migrate-*.sqlite3"))) == 1


def test_failed_migration_recovers_and_retry_succeeds(tmp_path, monkeypatch):
    import asyncio
    import sqlite3

    from alembic import command
    from alembic.config import Config
    from app.database.connection import create_engine

    root = tmp_path / "project"
    migrations = root / "app" / "database" / "migrations"
    shutil.copytree(ROOT / "app" / "database" / "migrations", migrations,
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "alembic.ini", root / "alembic.ini")
    monkeypatch.setattr(guard, "project_root", lambda: root)

    base_head = guard.expected_head("sqlite+aiosqlite:///unused.db")
    db_old = tmp_path / "old.db"
    url_old = f"sqlite+aiosqlite:///{db_old}"
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(migrations))
    cfg.attributes["database_url"] = url_old
    command.upgrade(cfg, base_head)
    con = sqlite3.connect(db_old)
    con.execute("insert into users (telegram_id, role, full_name, is_active, created_at, updated_at) "
                "values (77, 'COACH', 'Keep Me', 1, '2026-01-01', '2026-01-01')")
    con.commit()
    con.close()

    rev = migrations / "versions" / "zz_test_failure.py"
    template = (
        "from alembic import op\nimport sqlalchemy as sa\n"
        "revision = 'z9z9z9z9z9z9'\ndown_revision = '{down}'\n"
        "branch_labels = None\ndepends_on = None\n\n"
        "def upgrade():\n"
        "    op.create_table('retry_probe', sa.Column('id', sa.Integer(), primary_key=True))\n"
        "{raise_line}\n\n"
        "def downgrade():\n    raise RuntimeError('no downgrade')\n"
    )
    rev.write_text(template.format(down=base_head, raise_line="    raise RuntimeError('simulated failure')"))

    async def state(url):
        eng = create_engine(url)
        try:
            async with eng.connect() as conn:
                def read(sync):
                    tables = set(sync.exec_driver_sql(
                        "select name from sqlite_master where type='table'").scalars())
                    version = sync.exec_driver_sql("select version_num from alembic_version").scalar()
                    return tables, version
                return await conn.run_sync(read)
        finally:
            await eng.dispose()

    # Existing SQLite database: failure restores the pre-upgrade backup.
    backups = tmp_path / "backups"
    with pytest.raises(RuntimeError):
        _alembic_upgrade(url_old, backup_dir=backups)
    tables, version = asyncio.run(state(url_old))
    assert version == base_head and "retry_probe" not in tables
    con = sqlite3.connect(db_old)
    assert con.execute("select full_name from users where telegram_id=77").fetchone()[0] == "Keep Me"
    con.close()
    assert len(list(backups.glob("db-before-migrate-*.sqlite3"))) == 1

    # Fresh database: failure removes the partial file so the next start retries.
    db_new = tmp_path / "new.db"
    url_new = f"sqlite+aiosqlite:///{db_new}"
    with pytest.raises(RuntimeError):
        _alembic_upgrade(url_new, backup_dir=tmp_path / "backups-new")
    assert not db_new.exists()

    # Fix the revision; normal startup retries both databases successfully.
    rev.write_text(template.format(down=base_head, raise_line="    pass"))
    _alembic_upgrade(url_new, backup_dir=tmp_path / "backups-new")
    _alembic_upgrade(url_old, backup_dir=backups)
    for url in (url_new, url_old):
        tables, version = asyncio.run(state(url))
        assert version == "z9z9z9z9z9z9" and "retry_probe" in tables
    con = sqlite3.connect(db_old)
    assert con.execute("select full_name from users where telegram_id=77").fetchone()[0] == "Keep Me"
    con.close()


def test_backup_failure_stops_migration_before_upgrade(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "database" / "migrations"))
    command.upgrade(cfg, "p9f3a4b16c58")

    def fail_backup(database_url, backup_dir, keep=10):
        raise guard.MigrationSafetyError("simulated backup failure")

    monkeypatch.setattr("app.main.backup_database", fail_backup)
    with pytest.raises(guard.MigrationSafetyError):
        _alembic_upgrade(url, backup_dir=tmp_path / "backups")
    con = sqlite3.connect(db)
    assert con.execute("select version_num from alembic_version").fetchone()[0] == "p9f3a4b16c58"
    con.close()


STARTUP_CODE = (
    "import sys\n"
    "from pathlib import Path\n"
    "from app.main import _alembic_upgrade\n"
    "output = sys.argv[2]\n"
    "_alembic_upgrade(sys.argv[1], backup_dir=Path(output) if output != '-' else None)\n"
)


def _start_two_instances(url: str, backup_dir: Path | None):
    env = os.environ.copy()
    env["DATABASE_URL"] = url
    args = [sys.executable, "-c", STARTUP_CODE, url, str(backup_dir) if backup_dir else "-"]
    procs = [subprocess.Popen(args, cwd=ROOT, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) for _ in range(2)]
    results = [p.communicate(timeout=120) for p in procs]
    assert [p.returncode for p in procs] == [0, 0], results


def test_two_instances_start_simultaneously_on_same_database(tmp_path, monkeypatch):
    from alembic import command
    from alembic.config import Config

    head = guard.expected_head("sqlite+aiosqlite:///unused.db")

    # Fresh database: both instances initialize it; the file stays valid.
    fresh = tmp_path / "fresh.db"
    url = f"sqlite+aiosqlite:///{fresh}"
    _start_two_instances(url, None)
    con = sqlite3.connect(fresh)
    assert con.execute("select version_num from alembic_version").fetchone()[0] == head
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()

    # Existing database with pending safe migrations: both instances succeed,
    # one backup is made, and data is kept.
    old = tmp_path / "old.db"
    url2 = f"sqlite+aiosqlite:///{old}"
    monkeypatch.setenv("DATABASE_URL", url2)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "database" / "migrations"))
    command.upgrade(cfg, "p9f3a4b16c58")
    con = sqlite3.connect(old)
    con.execute(
        "insert into users (telegram_id, role, full_name, is_active, created_at, updated_at) "
        "values (77, 'COACH', 'Keep Me', 1, '2026-01-01', '2026-01-01')"
    )
    con.commit()
    con.close()

    backups = tmp_path / "backups"
    _start_two_instances(url2, backups)
    con = sqlite3.connect(old)
    assert con.execute("select version_num from alembic_version").fetchone()[0] == head
    assert con.execute("select full_name from users where telegram_id=77").fetchone()[0] == "Keep Me"
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()
    assert len(list(backups.glob("db-before-migrate-*.sqlite3"))) == 1


def test_postgres_backup_uses_pg_dump_and_fails_closed(tmp_path, monkeypatch):
    url = "postgresql+asyncpg://user:secret@db.example:5433/fitcoach"
    backup_dir = tmp_path / "backups"

    monkeypatch.setattr(guard.shutil, "which", lambda name: None)
    assert guard.backup_postgres_database(url, backup_dir) is None

    calls = []

    def fake_ok(cmd, env=None, **kw):
        calls.append((cmd, env))
        Path(cmd[cmd.index("-f") + 1]).write_bytes(b"PGDMP")   # like pg_dump -f
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(guard.shutil, "which", lambda name: "pg_dump")
    monkeypatch.setattr(guard.subprocess, "run", fake_ok)
    dest = guard.backup_postgres_database(url, backup_dir)
    assert dest is not None and dest.suffix == ".dump" and dest.parent == backup_dir
    cmd, env = calls[0]
    assert cmd[:3] == ["pg_dump", "-Fc", "--no-owner"]
    assert "-h" in cmd and "db.example" in cmd and "-p" in cmd and "5433" in cmd
    assert "fitcoach" in cmd
    assert env["PGPASSWORD"] == "secret"
    assert "secret" not in " ".join(cmd)

    # exit code 0 without a file is not a backup
    monkeypatch.setattr(guard.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""))
    with pytest.raises(guard.MigrationSafetyError):
        guard.backup_postgres_database(url, tmp_path / "empty")

    def fake_fail(cmd, env=None, **kw):
        return subprocess.CompletedProcess(cmd, 1, "", "connection refused")

    monkeypatch.setattr(guard.subprocess, "run", fake_fail)
    with pytest.raises(guard.MigrationSafetyError):
        guard.backup_postgres_database(url, backup_dir)


# ---------------- admin API after query rewrites ----------------
@pytest.fixture
async def admin_client(session_factory, tmp_path):
    bot = create_bot(SETTINGS, session=FakeTelegramSession())
    app = create_app(session_factory, LocalStorage(tmp_path), bot, SETTINGS)
    async with TestClient(TestServer(app)) as c:
        yield c


async def test_admin_dashboard_and_payments_aggregates(admin_client, session_factory):
    async with session_factory() as s:
        u = User(telegram_id=COACH_TG_ID, role=Role.COACH, full_name="Coach")
        s.add(u)
        await s.flush()
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        now = utcnow()
        s.add_all([
            Invoice(coach_id=c.id, plan=Plan.MONTHLY, amount=1000, status=InvoiceStatus.APPROVED,
                    is_simulated=False, expires_at=now, reviewed_at=now, original_amount=1000),
            Invoice(coach_id=c.id, plan=Plan.MONTHLY, amount=5000, status=InvoiceStatus.APPROVED,
                    is_simulated=True, expires_at=now, reviewed_at=now, original_amount=5000),
            Invoice(coach_id=c.id, plan=Plan.CREDITS, amount=700, status=InvoiceStatus.RECEIPT_SENT,
                    expires_at=now, original_amount=700, receipt_hash="same", credits=5),
            Invoice(coach_id=c.id, plan=Plan.CREDITS, amount=700, status=InvoiceStatus.RECEIPT_SENT,
                    expires_at=now, original_amount=700, receipt_hash="same", credits=5),
        ])
        await s.commit()

    r = await admin_client.get("/api/admin/dashboard", headers=auth(ADMIN_TG_ID, first_name="Admin"))
    assert r.status == 200, await r.text()
    d = await r.json()
    assert d["finance"]["revenue_total"] == 1000          # simulated invoice excluded
    assert d["finance"]["confirmed_payments"] == 2        # both approved rows counted
    assert d["finance"]["pending_payments"] == 2
    assert d["finance"]["credit_package_sales"] == 0      # only approved paid invoices count
    assert d["finance"]["subscription_sales"] == 1

    r = await admin_client.get("/api/admin/payments", headers=auth(ADMIN_TG_ID, first_name="Admin"))
    assert r.status == 200, await r.text()
    rows = await r.json()
    assert len(rows) == 2
    ids = sorted(i["id"] for i in rows)
    by_id = {i["id"]: i for i in rows}
    assert by_id[ids[0]]["duplicate_of"] == ids[1]
    assert by_id[ids[1]]["duplicate_of"] == ids[0]

    r = await admin_client.get("/api/admin/finance", headers=auth(ADMIN_TG_ID, first_name="Admin"))
    assert r.status == 200, await r.text()
    r = await admin_client.get("/api/admin/coaches", headers=auth(ADMIN_TG_ID, first_name="Admin"))
    assert r.status == 200, await r.text()


async def test_plan_create_dedupes_by_request_id_and_allows_identical_plans(admin_client, session_factory):
    async with session_factory() as s:
        u = User(telegram_id=COACH_TG_ID, role=Role.COACH, full_name="Coach")
        s.add(u)
        await s.flush()
        c = Coach(user_id=u.id)
        s.add(c)
        await s.flush()
        await subs.grant_days(s, c.id, 30, Plan.MONTHLY)
        await credit_service.add(s, c.id, 5, "admin")
        ex = Exercise(coach_id=None, name="اسکات", muscle_group="پا")
        s.add(ex)
        await s.commit()
        ex_id = ex.id
        before = await credit_service.balance(s, c.id)

    headers = auth(COACH_TG_ID, first_name="Coach")
    body = {"title": "P1", "athlete": {"name": "علی"},
            "sessions": [{"items": [{"id": ex_id, "sets": "3", "reps": "10"}]}]}

    # Double submit with the same request_id returns the first plan.
    r1 = await admin_client.post("/api/plans", headers=headers, json=body | {"request_id": "req-1"})
    r2 = await admin_client.post("/api/plans", headers=headers, json=body | {"request_id": "req-1"})
    assert r1.status == r2.status == 200, await r2.text()
    p1, p2 = await r1.json(), await r2.json()
    assert p1["id"] == p2["id"]

    # A new request_id, no request_id, or a changed body creates a new plan.
    r3 = await admin_client.post("/api/plans", headers=headers, json=body | {"request_id": "req-2"})
    r4 = await admin_client.post("/api/plans", headers=headers, json=body)
    r5 = await admin_client.post("/api/plans", headers=headers,
                                 json=body | {"request_id": "req-1", "title": "Q1"})
    assert r3.status == r4.status == r5.status == 200
    ids = {p1["id"], (await r3.json())["id"], (await r4.json())["id"], (await r5.json())["id"]}
    assert len(ids) == 4
    async with session_factory() as s:
        assert await credit_service.balance(s, c.id) == before - 4
