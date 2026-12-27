"""بررسی ساختار کامل GIF (بدون decode پیکسل‌ها). فقط امضای «GIF89a» برای تشخیص فایل ناقص کافی نیست."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class GifInfo:
    width: int
    height: int
    frames: int
    duration_ms: int


def inspect(raw: bytes) -> GifInfo | None:
    """همه‌ی بلوک‌ها را تا انتها (;) طی می‌کند. None یعنی GIF نیست، بریده شده یا خراب است."""
    if raw[:6] not in (b"GIF87a", b"GIF89a"):
        return None

    def skip_blocks(i: int) -> int:
        while True:
            n = raw[i]          # IndexError = فایل بریده
            i += 1 + n
            if n == 0:
                return i

    try:
        width, height = int.from_bytes(raw[6:8], "little"), int.from_bytes(raw[8:10], "little")
        flags, i = raw[10], 13
        if flags & 0x80:
            i += 3 * (2 << (flags & 7))
        frames = duration = 0
        while True:
            tag = raw[i]
            if tag == 0x3B:
                return GifInfo(width, height, frames, duration) if frames else None
            if tag == 0x21:
                if raw[i + 1] == 0xF9:
                    duration += 10 * int.from_bytes(raw[i + 4:i + 6], "little")
                i = skip_blocks(i + 2)
            elif tag == 0x2C:
                local = raw[i + 9]
                i += 10
                if local & 0x80:
                    i += 3 * (2 << (local & 7))
                i = skip_blocks(i + 1)   # +1: LZW minimum code size
                frames += 1
            else:
                return None
    except IndexError:
        return None
