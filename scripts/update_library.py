"""به‌روزرسانی عکس فوری (snapshot) کتابخانه‌ی پیش‌فرض حرکات از مخزن upstream.

    python scripts/update_library.py --check          # فقط تفاوت را نشان بده
    python scripts/update_library.py                  # آخرین commit شاخه‌ی main را بگیر و snapshot را بنویس
    python scripts/update_library.py --ref <sha>      # یک commit مشخص
    python scripts/update_library.py --from-file exercises.json --commit <sha>   # بدون شبکه

این اسکریپت فقط فایل‌های app/data/exercise_library/{exercises,manifest}.json را می‌نویسد.
دیتابیس را دست نمی‌زند؛ بعد از deploy، ربات در راه‌اندازی (یا دکمه‌ی «اعمال به‌روزرسانی» ادمین) snapshot
را همگام می‌کند و تغییراتِ سفارشیِ ادمین را حفظ می‌کند. هیچ‌چیز هنگام اجرای ربات از GitHub خوانده نمی‌شود
(به‌جز خودِ GIFها که از آدرسِ ثابتِ همان commit دانلود می‌شوند).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

REPO = "mohamedatef90/exercise-library"
ROOT = Path(__file__).resolve().parent.parent / "app" / "data" / "exercise_library"
REQUIRED = {"id", "name", "gif", "targetMuscles", "secondaryMuscles", "bodyParts", "equipment", "instructions"}


def resolve_sha(ref: str) -> str:
    if len(ref) == 40 and all(c in "0123456789abcdef" for c in ref):
        return ref
    out = subprocess.run(["git", "ls-remote", f"https://github.com/{REPO}.git", ref],
                         capture_output=True, text=True, timeout=60, check=True).stdout.split()
    if not out:
        sys.exit(f"ref «{ref}» پیدا نشد")
    return out[0]


def validate(data) -> None:
    if not isinstance(data, list) or not data:
        sys.exit("ساختار upstream نامعتبر است (فهرست خالی یا غیرفهرست)")
    ids = set()
    for x in data:
        if not isinstance(x, dict) or not REQUIRED <= x.keys():
            sys.exit(f"رکورد ناقص: {str(x)[:120]}")
        if x["id"] in ids:
            sys.exit(f"شناسه‌ی تکراری: {x['id']}")
        ids.add(x["id"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", default="main")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--from-file")
    ap.add_argument("--commit")
    a = ap.parse_args()

    if a.from_file:
        if not a.commit:
            sys.exit("با --from-file باید --commit هم بدهید")
        sha, raw = resolve_sha(a.commit), Path(a.from_file).read_bytes()
    else:
        sha = resolve_sha(a.ref)
        url = f"https://raw.githubusercontent.com/{REPO}/{sha}/exercises.json"
        with urllib.request.urlopen(url, timeout=120) as r:  # noqa: S310 (URL ثابت)
            raw = r.read()
    data = json.loads(raw)
    validate(data)

    old = {x["id"]: x for x in json.loads((ROOT / "exercises.json").read_text("utf-8"))} \
        if (ROOT / "exercises.json").exists() else {}
    new = {x["id"]: x for x in data}
    added, removed = new.keys() - old.keys(), old.keys() - new.keys()
    changed = [i for i in new.keys() & old.keys() if new[i] != old[i]]
    print(f"commit {sha[:10]} | کل: {len(new)} | جدید: {len(added)} | حذف‌شده در upstream: {len(removed)} | تغییر‌یافته: {len(changed)}")
    if a.check:
        return
    (ROOT / "exercises.json").write_bytes(raw)
    manifest = {
        "repo": f"https://github.com/{REPO}", "commit": sha, "count": len(new),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "gif_base_url": f"https://raw.githubusercontent.com/{REPO}/{sha}/gifs/",
        "declared_license": "MIT (طبق README مخزن؛ فایل LICENSE در مخزن وجود ندارد)",
        "data_origin": "ExerciseDB (طبق README مخزن)",
    }
    (ROOT / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", "utf-8")
    print("نوشته شد. حالا تست‌ها را اجرا و تغییر را commit کنید.")


if __name__ == "__main__":
    main()
