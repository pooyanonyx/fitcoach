"""انتزاع ذخیره‌سازی فایل. فعلاً روی دیسک محلی؛ برای S3 و مانند آن همین رابط را پیاده کنید."""
from __future__ import annotations

import re
import uuid
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.orm import Session

_PENDING = "delete_after_commit"


def delete_after_commit(session, storage: "LocalStorage", rel: str | None) -> None:
    """Remove a file once the transaction that stops referencing it has committed (never on rollback)."""
    if rel:
        session.info.setdefault(_PENDING, []).append((storage, rel))


@event.listens_for(Session, "after_commit")
def _delete_committed(session) -> None:
    for storage, rel in session.info.pop(_PENDING, []):
        storage.delete(rel)


@event.listens_for(Session, "after_soft_rollback")
def _keep_rolled_back(session, previous_transaction) -> None:
    if not previous_transaction.nested:
        session.info.pop(_PENDING, None)


class LocalStorage:
    def __init__(self, root: Path) -> None:
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def resolve(self, rel: str) -> Path:
        p = (self.root / rel).resolve()
        if self.root not in p.parents:  # جلوگیری از path traversal
            raise ValueError("invalid storage path")
        return p

    def new_path(self, folder: str, ext: str) -> str:
        ext = re.sub(r"[^a-z0-9]", "", ext.lower())[:5] or "bin"
        rel = f"{folder}/{uuid.uuid4().hex}.{ext}"
        self.resolve(rel).parent.mkdir(parents=True, exist_ok=True)
        return rel

    def exists(self, rel: str | None) -> bool:
        return bool(rel) and self.resolve(rel).is_file()

    def read(self, rel: str) -> bytes:
        return self.resolve(rel).read_bytes()

    def write(self, rel: str, data: bytes) -> None:
        self.resolve(rel).parent.mkdir(parents=True, exist_ok=True)
        target = self.resolve(rel)
        tmp = target.with_name(target.name + ".part")   # نوشتن اتمیک: فایل نیمه‌کاره هرگز با نام نهایی نمی‌ماند
        tmp.write_bytes(data)
        tmp.replace(target)

    def delete(self, rel: str | None) -> None:
        if rel:
            try:
                self.resolve(rel).unlink(missing_ok=True)
            except (OSError, ValueError):
                pass

    def prune_older_than(self, folder: str, days: int) -> int:
        import time
        d = self.root / folder
        if not d.is_dir():
            return 0
        cutoff, n = time.time() - days * 86400, 0
        for f in d.iterdir():
            if f.is_file() and f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)
                n += 1
        return n
