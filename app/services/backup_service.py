"""Automatic database backup with strict single-copy retention.

Rules:
* One successful backup stays on disk: ``STORAGE_ROOT/backups/fitcoach-latest.*``.
* The new copy is written to a temporary file and validated first.
* The previous backup is replaced atomically only after validation passes.
* A failed backup leaves the last valid backup untouched.
* SQLite uses the online backup API (safe while the bot runs) and checks
  ``PRAGMA integrity_check``. PostgreSQL uses ``pg_dump -Fc`` and checks the
  archive with ``pg_restore --list`` when available.
"""
from __future__ import annotations

import asyncio
import logging
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

from sqlalchemy.engine import make_url

from app.config import Settings

log = logging.getLogger(__name__)

BACKUP_DIR_NAME = "backups"
SQLITE_LATEST = "fitcoach-latest.sqlite3"
POSTGRES_LATEST = "fitcoach-latest.dump"


class BackupError(RuntimeError):
    """The backup could not be created or failed validation."""


def _sqlite_path(database_url: str) -> Path | None:
    try:
        url = make_url(database_url)
    except Exception:  # noqa: BLE001
        return None
    if not url.drivername.startswith("sqlite") or not url.database or url.database == ":memory:":
        return None
    return Path(url.database)


def _validate_sqlite(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise BackupError("SQLite backup file is empty or missing.")
    con = sqlite3.connect(str(path))
    try:
        rows = con.execute("PRAGMA integrity_check").fetchall()
        if rows != [("ok",)]:
            raise BackupError("SQLite backup integrity check failed.")
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "users" not in tables or "alembic_version" not in tables:
            raise BackupError("SQLite backup does not contain the FitCoach schema.")
        if con.execute("SELECT count(*) FROM alembic_version").fetchone()[0] != 1:
            raise BackupError("SQLite backup has no single database revision.")
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"SQLite backup is unreadable: {exc}") from exc
    finally:
        con.close()


def _create_sqlite_backup(database_url: str, dest: Path, tmp: Path) -> None:
    src_path = _sqlite_path(database_url)
    if src_path is None or not src_path.is_file():
        raise BackupError("SQLite database file was not found.")
    tmp.unlink(missing_ok=True)
    src = sqlite3.connect(src_path)
    dst = sqlite3.connect(tmp)
    try:
        with dst:
            src.backup(dst)  # consistent online copy, safe while the bot is writing
    except sqlite3.DatabaseError as exc:
        raise BackupError(f"SQLite backup failed: {exc}") from exc
    finally:
        src.close()
        dst.close()
    _validate_sqlite(tmp)
    os.replace(tmp, dest)


def _validate_postgres(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise BackupError("PostgreSQL backup file is empty or missing.")
    with path.open("rb") as fh:
        if fh.read(5) != b"PGDMP":
            raise BackupError("PostgreSQL backup does not have a custom-format header.")
    pg_restore = shutil.which("pg_restore")
    if pg_restore:
        proc = subprocess.run([pg_restore, "--list", str(path)], capture_output=True,
                              text=True, errors="replace", timeout=300)
        if proc.returncode != 0:
            raise BackupError("PostgreSQL backup archive check failed: " + (proc.stderr or "").strip()[-300:])


def _create_postgres_backup(database_url: str, dest: Path, tmp: Path) -> None:
    pg_dump = shutil.which("pg_dump")
    if not pg_dump:
        raise BackupError("pg_dump is not installed; PostgreSQL backup was skipped.")
    url = make_url(database_url)
    tmp.unlink(missing_ok=True)
    cmd = [pg_dump, "-Fc", "--no-owner", "--no-privileges", "-f", str(tmp)]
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
        raise BackupError(f"pg_dump failed: {exc}") from exc
    if proc.returncode != 0:
        tmp.unlink(missing_ok=True)
        raise BackupError("pg_dump failed: " + (proc.stderr or "").strip()[-300:])
    try:
        _validate_postgres(tmp)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, dest)


def run_auto_backup(database_url: str, backup_dir: Path) -> Path:
    """Create, validate and atomically publish one latest database backup."""
    backup_dir = Path(backup_dir)
    backup_dir.mkdir(parents=True, exist_ok=True)
    is_sqlite = database_url.startswith("sqlite")
    dest = backup_dir / (SQLITE_LATEST if is_sqlite else POSTGRES_LATEST)
    tmp = backup_dir / (f".{dest.name}.part")
    try:
        if is_sqlite:
            _create_sqlite_backup(database_url, dest, tmp)
        else:
            _create_postgres_backup(database_url, dest, tmp)
    except Exception as exc:
        tmp.unlink(missing_ok=True)
        raise BackupError(str(exc)) from exc
    # Only the new validated backup remains: remove a backup of the other DB type if any.
    other = backup_dir / (POSTGRES_LATEST if is_sqlite else SQLITE_LATEST)
    other.unlink(missing_ok=True)
    if dest.stat().st_size <= 0:
        raise BackupError("Published backup file is empty.")
    return dest


async def auto_backup(settings: Settings) -> Path:
    backup_dir = settings.storage_root / BACKUP_DIR_NAME
    path = await asyncio.to_thread(run_auto_backup, settings.database_url, backup_dir)
    log.info("automatic database backup saved: %s", path)
    return path
