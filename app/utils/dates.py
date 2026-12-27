from datetime import datetime, timedelta, timezone


def utcnow() -> datetime:
    """زمان فعلی به UTC. تمام زمان‌های داخلی برنامه UTC هستند."""
    return datetime.now(timezone.utc)


def as_utc(dt: datetime | None) -> datetime | None:
    """SQLite زمان را بدون منطقه‌ی زمانی برمی‌گرداند؛ این‌جا به UTC آگاه تبدیل می‌شود."""
    if dt is None:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def gregorian_to_jalali(gy: int, gm: int, gd: int) -> tuple[int, int, int]:
    g_d_m = [0, 31, 59, 90, 120, 151, 181, 212, 243, 273, 304, 334]
    gy2, gm2, gd2 = gy - 1600, gm - 1, gd - 1
    g_day_no = 365 * gy2 + (gy2 + 3) // 4 - (gy2 + 99) // 100 + (gy2 + 399) // 400
    g_day_no += g_d_m[gm2] + gd2
    if gm > 2 and ((gy % 4 == 0 and gy % 100 != 0) or gy % 400 == 0):
        g_day_no += 1
    j_day_no = g_day_no - 79
    j_np = j_day_no // 12053
    j_day_no %= 12053
    jy = 979 + 33 * j_np + 4 * (j_day_no // 1461)
    j_day_no %= 1461
    if j_day_no >= 366:
        jy += (j_day_no - 1) // 365
        j_day_no = (j_day_no - 1) % 365
    if j_day_no < 186:
        jm, jd = 1 + j_day_no // 31, 1 + j_day_no % 31
    else:
        jm, jd = 7 + (j_day_no - 186) // 30, 1 + (j_day_no - 186) % 30
    return jy, jm, jd


TEHRAN = timezone(timedelta(hours=3, minutes=30))


def fmt_date(dt: datetime | None, with_time: bool = False) -> str:
    """تاریخ شمسی (به وقت تهران)."""
    dt = as_utc(dt)
    if dt is None:
        return "—"
    dt = dt.astimezone(TEHRAN)
    jy, jm, jd = gregorian_to_jalali(dt.year, dt.month, dt.day)
    out = f"{jy}/{jm:02d}/{jd:02d}"
    return f"{out} {dt:%H:%M}" if with_time else out
