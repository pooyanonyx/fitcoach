"""بکاپ SQLite + پوشه‌ی storage (رسانه و رسیدها).  اجرا: python scripts/backup.py [پوشه‌ی مقصد]

برای PostgreSQL از pg_dump استفاده کنید (راهنما در README)."""
import shutil
import sqlite3
import sys
import tarfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.config import Settings  # noqa: E402

KEEP = 14


def main() -> int:
    s = Settings()
    dest = Path(sys.argv[1] if len(sys.argv) > 1 else "backups")
    dest.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if not s.database_url.startswith("sqlite"):
        print("دیتابیس SQLite نیست؛ از pg_dump استفاده کنید.")
        return 1
    db_path = Path(s.database_url.split("///", 1)[1])
    snap = dest / f"db-{stamp}.sqlite3"
    src, dst = sqlite3.connect(db_path), sqlite3.connect(snap)
    with dst:
        src.backup(dst)  # بکاپ سازگار حتی هنگام اجرای ربات
    src.close(), dst.close()
    with tarfile.open(dest / f"storage-{stamp}.tar.gz", "w:gz") as tar:
        if s.storage_root.exists():
            tar.add(s.storage_root, arcname="storage", filter=lambda ti: None if "/logs" in ti.name else ti)
    for pattern in ("db-*.sqlite3", "storage-*.tar.gz"):
        for old in sorted(dest.glob(pattern))[:-KEEP]:
            old.unlink()
    print(f"بکاپ ساخته شد: {snap.name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
