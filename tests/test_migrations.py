"""Fresh install, safe upgrade, and guard checks for database migrations."""
import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[1]


def _config(monkeypatch, path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{path}")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "database" / "migrations"))
    return cfg


def test_single_head_fresh_install_and_upgrade_keeps_rows(monkeypatch, tmp_path):
    fresh = tmp_path / "fresh.db"
    cfg = _config(monkeypatch, fresh)
    assert len(ScriptDirectory.from_config(cfg).get_heads()) == 1
    command.upgrade(cfg, "head")

    old = tmp_path / "old.db"
    cfg = _config(monkeypatch, old)
    command.upgrade(cfg, "o7e2f3b40d57")          # the v16 wallet/referral release
    con = sqlite3.connect(old)

    def insert(table, **values):
        # fill every other NOT NULL column without a default with a neutral value
        for _, name, kind, notnull, default, pk in con.execute(f"PRAGMA table_info({table})"):
            if notnull and default is None and not pk and name not in values:
                values[name] = "2025-01-01 00:00:00" if "DATE" in kind else 0 if "INT" in kind or "BOOL" in kind else ""
        con.execute(f"INSERT INTO {table} ({','.join(values)}) VALUES ({','.join('?' * len(values))})",
                    list(values.values()))

    insert("users", id=1, telegram_id=42, role="COACH")
    insert("coaches", id=1, user_id=1)
    insert("wallets", coach_id=1, balance=150000)
    insert("wallet_transactions", id=1, coach_id=1, amount=150000, balance_before=0, balance_after=150000)
    insert("credit_entries", id=1, coach_id=1, amount=7, source="admin")
    insert("invoices", id=1, coach_id=1, plan="MONTHLY", amount=300000, status="APPROVED")
    insert("programs", id=1, coach_id=1, title="old plan", status="ACTIVE")
    con.commit()
    con.close()

    command.upgrade(cfg, "head")
    con = sqlite3.connect(old)
    one = lambda q: con.execute(q).fetchone()[0]  # noqa: E731
    assert one("select balance from wallets") == 150000
    assert one("select sum(amount) from wallet_transactions") == 150000
    assert one("select sum(amount) from credit_entries") == 7
    assert one("select amount from invoices") == 300000
    assert one("select title from programs") == "old plan"
    assert one("PRAGMA integrity_check") == "ok"
    assert con.execute("PRAGMA foreign_key_check").fetchall() == []
    con.close()
    # Running the upgrade again (restart) changes nothing.
    command.upgrade(cfg, "head")
    con = sqlite3.connect(old)
    assert con.execute("select count(*) from users").fetchone()[0] == 1
    assert con.execute("select balance from wallets").fetchone()[0] == 150000
    assert con.execute("select version_num from alembic_version").fetchone()[0] == "t4a5b6c7d8e9"
    con.close()


def test_every_risky_upgrade_is_classified(monkeypatch, tmp_path):
    from app.database import migration_guard as guard

    cfg = _config(monkeypatch, tmp_path / "x.db")
    script = ScriptDirectory.from_config(cfg)
    risks = guard.scan_migration_risks(script)
    unclassified = {
        rev: ops for rev, ops in risks.items()
        if rev not in guard.DESTRUCTIVE_REVISIONS
        and rev not in guard.REVIEWED_DATA_CLEANUP_REVISIONS
    }
    assert unclassified == {}
    assert "t4a5b6c7d8e9" in guard.REVIEWED_DATA_CLEANUP_REVISIONS


def test_empty_database_is_initialized_to_head(tmp_path, monkeypatch):
    from app.database import migration_guard as guard
    from app.main import _alembic_upgrade

    db = tmp_path / "fresh.db"
    url = f"sqlite+aiosqlite:///{db}"
    _alembic_upgrade(url, backup_dir=tmp_path / "backups")
    con = sqlite3.connect(db)
    assert con.execute("select version_num from alembic_version").fetchone()[0] == guard.expected_head(url)
    assert con.execute("select count(*) from users").fetchone()[0] == 0
    assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    con.close()
    # No backup is made for a fresh database.
    assert not (tmp_path / "backups").exists()


def test_destructive_pending_migration_needs_approval_and_backs_up(monkeypatch, tmp_path):
    from app.database import migration_guard as guard
    from app.main import _alembic_upgrade

    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "app" / "database" / "migrations"))
    command.upgrade(cfg, "p9f3a4b16c58")
    con = sqlite3.connect(db)
    con.execute(
        "insert into users (telegram_id, role, full_name, is_active, created_at, updated_at) "
        "values (77, 'COACH', 'Keep Me', 1, '2026-01-01', '2026-01-01')"
    )
    con.commit()
    con.close()

    # Pretend the next pending migration is destructive.
    monkeypatch.setattr(guard, "DESTRUCTIVE_REVISIONS", {"q1b2c3d4e5f6": "test drop"})
    backup_dir = tmp_path / "backups"
    with pytest.raises(guard.DestructiveMigrationPending):
        _alembic_upgrade(url, backup_dir=backup_dir, allow_destructive=False)
    con = sqlite3.connect(db)
    assert con.execute("select version_num from alembic_version").fetchone()[0] == "p9f3a4b16c58"
    assert con.execute("select full_name from users where telegram_id=77").fetchone()[0] == "Keep Me"
    con.close()
    assert not backup_dir.exists()

    # With explicit approval the upgrade runs and a pre-upgrade backup exists.
    _alembic_upgrade(url, backup_dir=backup_dir, allow_destructive=True)
    con = sqlite3.connect(db)
    assert con.execute("select version_num from alembic_version").fetchone()[0] == guard.expected_head(url)
    assert con.execute("select full_name from users where telegram_id=77").fetchone()[0] == "Keep Me"
    con.close()
    backups = list(backup_dir.glob("db-before-migrate-*.sqlite3"))
    assert len(backups) == 1
    bcon = sqlite3.connect(backups[0])
    assert bcon.execute("select full_name from users where telegram_id=77").fetchone()[0] == "Keep Me"
    assert bcon.execute("select version_num from alembic_version").fetchone()[0] == "p9f3a4b16c58"
    bcon.close()


def test_existing_unversioned_database_is_refused_without_changes(tmp_path):
    from app.database import migration_guard as guard
    from app.main import _alembic_upgrade

    db = tmp_path / "manual.db"
    con = sqlite3.connect(db)
    con.execute("create table users (id integer primary key, name text)")
    con.execute("insert into users (name) values ('keep')")
    con.commit()
    con.close()
    with pytest.raises(guard.UnversionedDatabaseError):
        _alembic_upgrade(f"sqlite+aiosqlite:///{db}")
    con = sqlite3.connect(db)
    assert con.execute("select name from users").fetchall() == [("keep",)]
    assert con.execute("select name from sqlite_master where type='table'").fetchall() == [("users",)]
    con.close()
