"""Fresh install and upgrade of a database holding historical data."""
import sqlite3
from pathlib import Path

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
