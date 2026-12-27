"""اعتبارسنجی initData طبق مستندات Telegram Mini Apps. فقط هویت؛ مجوز جداگانه بررسی می‌شود."""
import hashlib
import hmac
import json
import time
from urllib.parse import parse_qsl

MAX_AGE = 3600  # پس از یک ساعت باید Mini App دوباره باز شود


def validate(init_data: str, bot_token: str, now: float | None = None) -> dict | None:
    try:
        data = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
        given = data.pop("hash")
        check = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(hmac.new(secret, check.encode(), hashlib.sha256).hexdigest(), given):
            return None
        age = (now or time.time()) - int(data["auth_date"])
        user = json.loads(data["user"])
        return {"id": int(user["id"]), "name": str(user.get("first_name", ""))[:100], "username": user.get("username"),
                "start": data.get("start_param", "")[:40]} if -60 <= age <= MAX_AGE else None
    except (KeyError, ValueError, TypeError):
        return None
