"""آزمون واقعی ارسال GIF روی تلگرام.

    python scripts/verify_gif_delivery.py --chat-id <شناسه‌ی عددی شما> [--count 6] [--file my.gif ...]

چند GIF کتابخانه (از کوچک تا بزرگ) و فایل‌های دلخواه را می‌فرستد، نسخه‌ی تبدیل‌شده‌ی تلگرام را دوباره
دانلود می‌کند و تعداد فریم/مدت/ابعاد را با اصل مقایسه می‌کند (برای شمارش فریم، ffprobe لازم است).
"""
from __future__ import annotations

import argparse
import asyncio
import io
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aiogram.types import BufferedInputFile  # noqa: E402

from app.bot.setup import create_bot  # noqa: E402
from app.config import Settings  # noqa: E402
from app.services import gif, library_service as ls  # noqa: E402


def mp4_frames(raw: bytes) -> int | None:
    if not shutil.which("ffprobe"):
        return None
    with tempfile.TemporaryDirectory() as d:
        p = Path(d) / "a.mp4"
        p.write_bytes(raw)
        out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_frames", "-show_entries",
                              "stream=nb_read_frames", "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout
    return int(out.strip().strip(",") or 0) or None


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chat-id", type=int, required=True)
    ap.add_argument("--count", type=int, default=6)
    ap.add_argument("--file", action="append", default=[])
    args = ap.parse_args()

    records, man = ls.load_snapshot()
    wanted = [c["id"] for c in ls.load_curated() if "id" in c]
    step = max(1, len(wanted) // args.count)
    by_id = {r["id"]: r for r in records}
    items = [(by_id[i]["name"], await ls.http_fetch(man["gif_base_url"] + by_id[i]["gif"]))
             for i in wanted[::step][:args.count]]
    items += [(Path(f).name, Path(f).read_bytes()) for f in args.file]

    bot, failed = create_bot(Settings()), 0
    try:
        for name, raw in sorted(items, key=lambda x: len(x[1])):
            src = gif.inspect(raw)
            if src is None:
                print(f"FAIL {name}: فایل اصلی ناقص است")
                failed += 1
                continue
            msg = await bot.send_animation(args.chat_id, BufferedInputFile(raw, "exercise.gif"), caption=name)
            anim = msg.animation
            frames = None
            if anim:
                buf = io.BytesIO()
                await bot.download(anim.file_id, destination=buf)
                frames = mp4_frames(buf.getvalue())
            ok = anim is not None and (src.frames == 1 or frames is None or frames > 1)
            failed += not ok
            got = f"{anim.mime_type} {anim.width}x{anim.height} {anim.duration}s frames={frames}" if anim else "بدون animation"
            print(f"{'OK  ' if ok else 'FAIL'} {name}: اصل {len(raw) // 1024}KB {src.width}x{src.height} "
                  f"frames={src.frames} {src.duration_ms / 1000:.1f}s → تلگرام {got}")
    finally:
        await bot.session.close()
    print("پیام‌ها را در تلگرام هم با چشم بررسی کنید که حرکت می‌کنند.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
