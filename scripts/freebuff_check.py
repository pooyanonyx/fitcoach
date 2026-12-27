"""Send one short test request to the Freebuff Developer API and print the reply.

Usage: python scripts/freebuff_check.py
Requires FREEBUFF_API_KEY and (optionally) FREEBUFF_BASE_URL in .env or the environment.
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.services import freebuff  # noqa: E402


async def main() -> None:
    reply = await freebuff.reply_text(
        [{"role": "user", "content": "Say hello to FitCoach in one short sentence."}],
        max_tokens=60,
    )
    print(reply)


if __name__ == "__main__":
    asyncio.run(main())
