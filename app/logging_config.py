"""راه‌اندازی لاگ. توکن ربات هرگز در لاگ نوشته نمی‌شود."""
from __future__ import annotations

import logging
import re
from logging.handlers import RotatingFileHandler
from pathlib import Path

_TOKEN_RE = re.compile(r"\d{5,}:[A-Za-z0-9_-]{30,}")


class RedactTokenFilter(logging.Filter):
    """هر چیزی شبیه توکن ربات را قبل از نوشتن حذف می‌کند."""

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if _TOKEN_RE.search(message):
            record.msg = _TOKEN_RE.sub("[REDACTED_TOKEN]", message)
            record.args = None
        return True


def setup_logging(level: str = "INFO", log_dir: Path | None = None) -> None:
    fmt = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    redact = RedactTokenFilter()

    handlers: list[logging.Handler] = [logging.StreamHandler()]
    if log_dir is not None:
        log_dir.mkdir(parents=True, exist_ok=True)
        handlers.append(
            RotatingFileHandler(
                log_dir / "fitcoach.log",
                maxBytes=2_000_000,
                backupCount=5,
                encoding="utf-8",
            )
        )

    root = logging.getLogger()
    for old in list(root.handlers):
        root.removeHandler(old)
    for handler in handlers:
        handler.setFormatter(fmt)
        handler.addFilter(redact)
        root.addHandler(handler)
    root.setLevel(level.upper())
