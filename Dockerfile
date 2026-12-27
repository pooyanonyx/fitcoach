# trixie: نسخه‌ی pg_dump آن (۱۷) از سرور PostgreSQL 16 جلوتر است و بکاپ پیش از مهاجرت کار می‌کند.
FROM python:3.12-slim-trixie
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends postgresql-client && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd -m bot && mkdir -p /app/storage && chown -R bot /app/storage
# با root شروع می‌شود فقط برای اصلاح مالکیت پوشه‌ی mount‌شده؛ برنامه با کاربر bot اجرا می‌شود.
ENTRYPOINT ["sh", "/app/deploy/docker-entrypoint.sh"]
CMD ["python", "run.py"]
