# Database initialization and migrations

FitCoach uses Alembic plus SQLAlchemy models. The migration chain in
`app/database/migrations/versions/` is the single way to create or change the
database schema. The models and the migrations must describe the same schema.

## Startup behavior

When the bot starts (`app/main.py`):

1. **Completely empty database** (no tables): the bot runs all migrations to
   `head` automatically, even when `AUTO_MIGRATE=false`. The result is the
   complete latest schema.
2. **Existing database**:
   - If `AUTO_MIGRATE=true`, pending migrations are checked and then applied.
     Migration checks and upgrades are serialized with an OS file lock keyed
     by `DATABASE_URL` (one host), so two processes starting together do not
     migrate at the same time. PostgreSQL migrations also take a
     session-level `pg_advisory_lock` in `env.py`; this serializes upgrades
     across hosts that share one database. A second host waits, then sees
     that the database is already at `head` and does nothing.
   - If `AUTO_MIGRATE=false`, no migration runs. The bot checks that the
     database is at the latest revision (`alembic_version`) and that the core
     tables/columns exist. If not, it stops and asks for a manual
     `alembic upgrade head`.
3. Startup then runs idempotent seed functions (default products, exercise
   seeds, library repair). Running them again does not duplicate or overwrite
   user data.

The bot does not create tables from models at startup (`create_all` is only
used by tests). This avoids two competing schema sources.

## Protection for existing data

Before an automatic upgrade of an existing database:

- The database must have a valid `alembic_version`. A database with tables but
  no Alembic version is refused and is not changed.
- The current revision must exist in this code's migration chain. Unknown
  revisions are refused.
- Pending revisions are scanned. An `upgrade()` that drops a table, column or
  constraint, deletes rows, or contains DROP/TRUNCATE/ALTER...DROP is treated
  as **destructive**.
- If a destructive revision is pending, startup stops with an error. Nothing
  runs automatically. Two reviewed cleanup migrations that only delete obsolete
  configuration keys are listed in `REVIEWED_DATA_CLEANUP_REVISIONS` in
  `app/database/migration_guard.py`.
- For an existing SQLite database, a consistent copy is written to
  `STORAGE_ROOT/backups/db-before-migrate-<timestamp>.sqlite3` before the
  upgrade (the last 10 copies are kept). For PostgreSQL, when `pg_dump` is
  installed on the host, a custom-format dump is written to
  `STORAGE_ROOT/backups/db-before-migrate-<timestamp>.dump` before the
  upgrade (last 10 kept). If `pg_dump` fails, the upgrade stops. If
  `pg_dump` is not installed, the bot logs a warning and upgrades; take a
  manual dump or provider snapshot in that case.

A test checks that every risky operation found in migration files is
classified either as reviewed cleanup or as destructive. A new destructive
migration cannot pass the test suite without being classified.

## Approving a destructive migration

1. Stop the bot.
2. Take a full backup (database and `STORAGE_ROOT`).
3. Review the migration and add it to `DESTRUCTIVE_REVISIONS` in
   `app/database/migration_guard.py` with a short reason.
4. Run `alembic upgrade head` manually, or set
   `ALLOW_DESTRUCTIVE_MIGRATIONS=true` for one start and turn it off after.
5. Verify the data, then start the bot.

Do not keep `ALLOW_DESTRUCTIVE_MIGRATIONS=true` in production.

## Partial failures

Each migration runs inside one Alembic transaction. SQLite table rebuilds use
batch mode. `alembic_version` becomes `head` only after the last migration
succeeds. On PostgreSQL a failed migration rolls back its transaction and the
next normal restart retries the same pending migrations automatically. On
SQLite, where DDL is not transactional, a failed upgrade of an existing
database is restored automatically from the pre-upgrade backup, and a failed
first-time init removes the partial file; the next restart retries cleanly.
If a migration fails every time, the error is real and needs a code fix:

1. Read the log error.
2. Stop the bot.
3. Restore the database from the pre-upgrade backup (and `STORAGE_ROOT` if
   files changed).
4. Fix the migration on a copy of the data, then run `alembic upgrade head`.

Do not edit a migration that has already been applied to a real database. Add
a new revision instead.

## Backups and recovery

- Docker: the image ships `pg_dump`, so a pending migration first writes
  `./storage/backups/db-before-migrate-*.dump`; if that fails, the bot does not
  start. Restore with `pg_restore --clean --if-exists -d <database> <file>`.
  These dumps contain user data and sit on the same disk; copy them elsewhere.
- The container starts as root only to give the `bot` user (uid 1000)
  ownership of `./storage`, then drops privileges.

### Automatic database backup

- The scheduler creates one daily backup of the database in `STORAGE_ROOT/backups/`:
  `fitcoach-latest.sqlite3` (SQLite) or `fitcoach-latest.dump` (PostgreSQL).
- The new copy is written to a temporary file and validated first. SQLite checks
  `PRAGMA integrity_check` and the FitCoach schema/revision. PostgreSQL checks the
  archive header and `pg_restore --list` when available.
- Only after validation does the new file replace the previous one by atomic rename.
  A failed backup keeps the last valid backup untouched. Only one backup is kept.
- If a backup fails, the job retries after one hour and logs the error.
- SQLite restore: stop the bot, replace the database file with
  `STORAGE_ROOT/backups/fitcoach-latest.sqlite3`, then start the bot (with
  `AUTO_MIGRATE=true` if revisions differ).
- PostgreSQL restore: stop the bot and run
  `pg_restore --clean --if-exists -d <database> storage/backups/fitcoach-latest.dump`,
  then start the bot.
- Backups contain user data. Copy them to another disk or host if you need
  protection against disk loss. For a full manual backup including media files,
  use `python scripts/backup.py`.

### SQLite (development / small installs)

- Before auto-upgrade: automatic copy in `STORAGE_ROOT/backups/`.
- Manual full backup: `python scripts/backup.py [destination]`. It creates a
  consistent database snapshot and a storage archive (receipts, media).
- Schedule it with cron/systemd timer. Keep copies on another disk or host.
- Restore: stop the bot, replace the database file and extract the storage
  archive, then start the bot. A restored database at an older revision is
  upgraded safely on the next run with `AUTO_MIGRATE=true`.

### PostgreSQL (production)

- Before each deploy: `pg_dump -Fc -U fitcoach fitcoach > backup-YYYYMMDD.dump`
  (or use the hosting provider snapshot).
- Also back up `STORAGE_ROOT` (receipts, GIFs, exports).
- Restore: stop the bot, restore with `pg_restore`, restore `STORAGE_ROOT`,
  then start the bot.
- Test a restore on a separate database before launch.

## Adding a migration

1. Change models in `app/database/models/`.
2. Generate a revision with Alembic, or write one by hand, using the current
   single head as `down_revision`.
3. Keep `upgrade()` additive: add tables/columns with defaults or nullable,
   back-fill data, keep old columns until a later deliberate cleanup.
4. Do not write a `downgrade()` that drops user data. Raise `RuntimeError` and
   refer to backup restore, as existing migrations do.
5. Run `pytest tests/test_migrations.py`. Update tests that assert the head
   revision.
6. Confirm fresh install: delete a temporary SQLite file and run
   `alembic upgrade head` on it.

Migrations are version-controlled in `app/database/migrations/versions/`. Keep
exactly one head (`alembic heads`); the startup check refuses multiple heads.
