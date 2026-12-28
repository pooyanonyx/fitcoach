"""Searchable Persian food database for the nutrition planner.

Data lives in ``app/data/foods_fa.json`` (values per 100 g). Search is fast,
case-insensitive and tolerant of Arabic/Persian letter variants and ZWNJ.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA_FILE = Path(__file__).resolve().parents[1] / "data" / "foods_fa.json"

# Display order of categories in the picker.
CATEGORIES: dict[str, str] = {
    "grains": "نان و غلات",
    "protein": "پروتئین",
    "legumes": "حبوبات",
    "dairy": "لبنیات",
    "vegetables": "سبزیجات",
    "fruits": "میوه‌ها",
    "nuts": "مغزها و دانه‌ها",
    "fats": "روغن‌ها",
    "traditional": "غذاهای سنتی",
    "drinks": "نوشیدنی‌ها",
    "snacks": "تنقلات و شیرینی",
}
POPULAR_LIMIT = 12

_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
_SPACE = re.compile(r"\s+")


def normalize(text: str | None) -> str:
    text = str(text or "")
    text = text.replace("ي", "ی").replace("ى", "ی").replace("ك", "ک")
    text = text.replace("ة", "ه").replace("ۀ", "ه").replace("\u200c", " ")
    text = _DIACRITICS.sub("", text)
    text = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
    text = text.replace("آ", "ا").replace("أ", "ا").replace("إ", "ا")
    return _SPACE.sub(" ", text).strip().lower()


@lru_cache(maxsize=1)
def _items() -> tuple[dict, ...]:
    raw = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    out = []
    for row in raw.get("items", []):
        item = {
            "id": str(row["id"]),
            "name": str(row["name"]),
            "cat": str(row["cat"]),
            "kcal": float(row.get("kcal", 0)),
            "protein": float(row.get("protein", 0)),
            "carbs": float(row.get("carbs", 0)),
            "fat": float(row.get("fat", 0)),
            "fiber": float(row.get("fiber", 0) or 0),
            "serving_g": int(row.get("serving_g") or 100),
            "serving_label": str(row.get("serving_label") or "۱۰۰ گرم"),
            "popular": bool(row.get("popular")),
        }
        item["_search"] = normalize(" ".join(
            [item["name"], str(row.get("aliases") or ""), CATEGORIES.get(item["cat"], "")]))
        out.append(item)
    return tuple(out)


def public_item(item: dict) -> dict:
    return {k: v for k, v in item.items() if not k.startswith("_")}


def categories() -> list[dict]:
    return [{"key": k, "label": v} for k, v in CATEGORIES.items()]


def search(query: str = "", category: str = "", limit: int = 20, offset: int = 0) -> dict:
    """Return a small page of foods. Empty query shows a short popular list, never the full database."""
    q = normalize(query)
    cat = category if category in CATEGORIES else ""
    rows = list(_items())
    if cat:
        rows = [r for r in rows if r["cat"] == cat]
    if q:
        tokens = [t for t in q.split(" ") if t]
        rows = [r for r in rows if all(tok in r["_search"] for tok in tokens)]
        rows.sort(key=lambda r: (0 if normalize(r["name"]).startswith(tokens[0]) else 1,
                                 0 if r["popular"] else 1, r["name"]))
    else:
        rows.sort(key=lambda r: (0 if r["popular"] else 1, list(CATEGORIES).index(r["cat"]), r["name"]))
        if not cat:
            rows = rows[:POPULAR_LIMIT]
    total = len(rows)
    limit = max(1, min(int(limit or 20), 40))
    offset = max(0, int(offset or 0))
    return {
        "items": [public_item(r) for r in rows[offset:offset + limit]],
        "total": total,
        "categories": categories(),
        "popular": not q and not cat,
    }
