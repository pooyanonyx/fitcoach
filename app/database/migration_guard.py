"""Safety checks for automatic database migrations.

Rules:
* A completely fresh database is initialized from the migration chain.
* An existing database is upgraded only when its current revision is known
  (``alembic_version``) and no pending revision is destructive.
* A migration is treated as destructive when its ``upgrade()`` drops a table,
  column or constraint, deletes rows, or runs DROP/TRUNCATE/ALTER...DROP SQL.
* Destructive migrations need deliberate approval: either add the revision to
  ``DESTRUCTIVE_REVISIONS`` and run ``alembic upgrade head`` manually after a
  backup, or set ``ALLOW_DESTRUCTIVE_MIGRATIONS=true``.
* Small, reviewed cleanup migrations (for example removing obsolete config
  keys) are listed in ``REVIEWED_DATA_CLEANUP_REVISIONS``.
* Before an automatic upgrade of an existing SQLite database, a copy is made
  in the backup directory.
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import logging
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url

from app.database.connection import create_engine

log = logging.getLogger("fitcoach")

# Revisions whose upgrade() drops tables/columns or deletes user data.
# Nothing is listed yet: all current upgrade() functions are additive.
# Example:
#   DESTRUCTIVE_REVISIONS = {
#       "abc123def456": "drops legacy table foo; export it first",
#   }
DESTRUCTIVE_REVISIONS: dict[str, str] = {}

# Reviewed, limited cleanups. Only DELETE of known non-critical rows is allowed.
# The scan test fails if any other risky operation is not classified here or in
# DESTRUCTIVE_REVISIONS.
REVIEWED_DATA_CLEANUP_REVISIONS: dict[str, str] = {
    "t4a5b6c7d8e9": "deletes only obsolete price/payment keys from app_settings",
}

RISK_PATTERN = re.compile(
    r"\b(drop_table|drop_column|drop_constraint|delete\s+from|truncate|drop\s+table|drop\s+column)\b",
    re.IGNORECASE,
)


class MigrationSafetyError(RuntimeError):
    """Base error for a refused automatic migration."""


class UnversionedDatabaseError(MigrationSafetyError):
    """Existing tables found, but no Alembic version table."""


class DestructiveMigrationPending(MigrationSafetyError):
    """One or more pending migrations can destroy data and need approval."""


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


@contextmanager
def migration_lock(database_url: str, *, wait_seconds: float = 120.0):
    """Serialize migration checks and upgrades across processes on one host.

    Uses an OS file lock keyed by the database URL. A second process waits for
    the first one to finish, then re-reads the database revision and usually
    finds nothing pending. For deployments on several hosts sharing one
    PostgreSQL server, use a single migration job or a PostgreSQL advisory lock.
    """
    key = hashlib.sha256(database_url.encode()).hexdigest()[:16]
    path = Path(tempfile.gettempdir()) / f"fitcoach-migrate-{key}.lock"
    handle = open(path, "a+b")
    try:
        handle.seek(0, os.SEEK_END)
        if handle.tell() == 0:
            handle.write(b"0")
            handle.flush()
        deadline = time.monotonic() + wait_seconds
        while True:
            try:
                if os.name == "nt":
                    import msvcrt
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise MigrationSafetyError(
                        "Another database migration is still in progress; try again later."
                    )
                time.sleep(0.25)
        yield
    finally:
        try:
            if os.name == "nt":
                import msvcrt
                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        handle.close()


def alembic_config(database_url: str) -> Config:
    root = project_root()
    cfg = Config(str(root / "alembic.ini"))
    cfg.set_main_option("script_location", str(root / "app" / "database" / "migrations"))
    cfg.attributes["database_url"] = database_url
    return cfg


def script_directory(database_url: str) -> ScriptDirectory:
    return ScriptDirectory.from_config(alembic_config(database_url))


def expected_head(database_url: str) -> str:
    heads = script_directory(database_url).get_heads()
    if len(heads) != 1:
        raise MigrationSafetyError(f"Expected one migration head, found: {sorted(heads)}")
    return heads[0]


def scan_upgrade_source(source: str) -> list[str]:
    """Return risky operation names found inside a migration's upgrade()."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return ["unreadable migration source"]
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == "upgrade":
            body = ast.get_source_segment(source, node) or ""
            return sorted({m.group(1).lower().replace("\n", " ")
                           for m in RISK_PATTERN.finditer(body)})
    return []


def scan_migration_risks(script: ScriptDirectory) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for rev in script.walk_revisions():
        path = Path(rev.path)
        if not path.exists():
            continue
        ops = scan_upgrade_source(path.read_text(encoding="utf-8"))
        if ops:
            found[rev.revision] = ops
    return found


def pending_revisions(script: ScriptDirectory, current: str) -> list[str]:
    head = script.get_current_head()
    if head is None or current == head:
        return []
    if script.get_revision(current) is None:
        raise MigrationSafetyError(
            f"Database revision {current!r} is not in this code's migration history. "
            "Refusing to guess or rewrite the schema."
        )
    # iterate_revisions returns newest first; reverse for upgrade order
    return [r.revision for r in reversed(list(script.iterate_revisions(head, current)))]


def blocking_pending_revisions(script: ScriptDirectory, current: str) -> list[tuple[str, str]]:
    risks = scan_migration_risks(script)
    blocked: list[tuple[str, str]] = []
    for rev in pending_revisions(script, current):
        if rev in DESTRUCTIVE_REVISIONS:
            blocked.append((rev, DESTRUCTIVE_REVISIONS[rev]))
            continue
        ops = risks.get(rev, [])
        if ops and rev not in REVIEWED_DATA_CLEANUP_REVISIONS:
            blocked.append((rev, "detected risky operation(s): " + ", ".join(ops)))
    return blocked


def sqlite_database_path(database_url: str) -> Path | None:
    """Return the on-disk SQLite path, or None for other databases / memory."""
    try:
        url = make_url(database_url)
    except Exception:  # noqa: BLE001
        return None
    if not url.drivername.startswith("sqlite"):
        return None
    if not url.database or url.database == ":memory:":
        return None
    return Path(url.database)


def backup_sqlite_database(database_url: str, backup_dir: Path, keep: int = 10) -> Path | None:
    """Make a consistent copy of an on-disk SQLite database before migrating."""
    src_path = sqlite_database_path(database_url)
    if src_path is None or not src_path.exists():
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    dest = backup_dir / f"db-before-migrate-{stamp}.sqlite3"
    src, dst = sqlite3.connect(src_path), sqlite3.connect(dest)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    for old in sorted(backup_dir.glob("db-before-migrate-*.sqlite3"))[:-keep]:
        old.unlink()
    return dest


def restore_sqlite_database(backup_path: Path, database_url: str) -> bool:
    """Put a pre-upgrade SQLite copy back after a failed migration.

    SQLite DDL is not transactional in Alembic, so a failed migration can
    leave a new table or column behind. Restoring the backup makes the next
    normal restart retry from a clean pre-upgrade state.
    """
    target = sqlite_database_path(database_url)
    if target is None or not backup_path.exists():
        return False
    src = sqlite3.connect(backup_path)
    dst = sqlite3.connect(target)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()
    return True


def discard_sqlite_database(database_url: str) -> bool:
    """Remove a partially created fresh SQLite file after a failed first init."""
    path = sqlite_database_path(database_url)
    if path is None:
        return False
    removed = False
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        try:
            if candidate.exists():
                candidate.unlink()
                removed = True
        except OSError:
            pass
    return removed


def backup_postgres_database(database_url: str, backup_dir: Path, keep: int = 10) -> Path | None:
    """Dump a PostgreSQL database before migrating, when ``pg_dump`` is installed.

    Returns None when the URL is not PostgreSQL or ``pg_dump`` is not found.
    Raises MigrationSafetyError when pg_dump exists but fails, so the upgrade
    stops instead of running without a backup.
    """
    try:
        url = make_url(database_url)
    except Exception:  # noqa: BLE001
        return None
    if not url.drivername.startswith("postgresql"):
        return None
    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        return None
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    dest = backup_dir / f"db-before-migrate-{stamp}.dump"
    cmd = [pg_dump, "-Fc", "--no-owner", "--no-privileges", "-f", str(dest)]
    if url.host:
        cmd += ["-h", str(url.host)]
    if url.port:
        cmd += ["-p", str(url.port)]
    if url.username:
        cmd += ["-U", str(url.username)]
    if url.database:
        cmd += ["-d", str(url.database)]
    env = os.environ.copy()
    if url.password:
        env["PGPASSWORD"] = str(url.password)
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, errors="replace", timeout=1800)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MigrationSafetyError(f"PostgreSQL backup (pg_dump) failed: {exc}") from exc
    if proc.returncode != 0:
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            pass
        detail = (proc.stderr or "").strip()[-500:]
        raise MigrationSafetyError(f"PostgreSQL backup (pg_dump) failed: {detail}")
    if not dest.is_file() or dest.stat().st_size == 0:
        raise MigrationSafetyError("PostgreSQL backup (pg_dump) produced no file")
    for old in sorted(backup_dir.glob("db-before-migrate-*.dump"))[:-keep]:
        old.unlink()
    return dest


def backup_database(database_url: str, backup_dir: Path, keep: int = 10) -> Path | None:
    """Choose the backup method for the database URL."""
    if database_url.startswith("sqlite"):
        return backup_sqlite_database(database_url, backup_dir, keep=keep)
    return backup_postgres_database(database_url, backup_dir, keep=keep)


async def read_database_revision(database_url: str) -> tuple[bool, str | None]:
    """Return (has_any_table, alembic_revision)."""
    engine = create_engine(database_url)
    try:
        async with engine.connect() as conn:
            def read(sync_conn) -> tuple[bool, str | None]:
                db = inspect(sync_conn)
                if not db.get_table_names():
                    return False, None
                if not db.has_table("alembic_version"):
                    return True, None
                row = sync_conn.execute(text("SELECT version_num FROM alembic_version")).first()
                return True, (row[0] if row else None)

            return await conn.run_sync(read)
    finally:
        await engine.dispose()


def check_existing_database(database_url: str, *, allow_destructive: bool) -> tuple[str, list[str]]:
    """Inspect an existing database and return (current_revision, pending).

    Raises UnversionedDatabaseError or DestructiveMigrationPending when the
    database must not be changed automatically.
    """
    has_tables, current = asyncio.run(read_database_revision(database_url))
    if not has_tables:
        return "", []
    if not current:
        raise UnversionedDatabaseError(
            "Database has tables but no alembic_version row. It was not created by "
            "Alembic. Refusing to modify it automatically; take a backup and inspect it."
        )
    script = script_directory(database_url)
    pending = pending_revisions(script, current)
    if not pending:
        return current, []
    blocked = blocking_pending_revisions(script, current)
    if blocked and not allow_destructive:
        details = "; ".join(f"{rev}: {reason}" for rev, reason in blocked)
        raise DestructiveMigrationPending(
            f"Pending destructive migration(s) need explicit approval: {details}"
        )
    return current, pending
