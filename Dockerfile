FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# Create non-root user before copying application files
RUN groupadd --gid 1000 appuser \
    && useradd --uid 1000 --gid 1000 --shell /bin/bash --create-home appuser

COPY requirements.txt .
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt

COPY --chown=appuser:appuser . .
RUN chmod +x /app/docker-entrypoint.sh

# Collect static assets at build time using throwaway subshell env vars only
# (never persisted in image ENV; collectstatic does not connect to DB or TMDb).
RUN SECRET_KEY=build-only-dummy \
    DEBUG=True \
    ALLOWED_HOSTS=localhost \
    DB_NAME=dummy \
    DB_USER=dummy \
    DB_PASSWORD=dummy \
    DB_HOST=localhost \
    DB_PORT=5432 \
    TMDB_API_KEY=dummy \
    python manage.py collectstatic --noinput \
    && chown -R appuser:appuser /app/staticfiles

USER appuser

EXPOSE 8000

ENTRYPOINT ["./docker-entrypoint.sh"]

# Set REDIS_URL (done automatically in docker-compose.yml) to share cache
# entries and DRF throttle counters across Gunicorn workers; when unset,
# CACHES falls back to per-process LocMemCache.
CMD ["gunicorn", "movie_recommendation.wsgi:application", "--bind", "0.0.0.0:8000", "--workers", "2", "--threads", "2", "--timeout", "60", "--access-logfile", "-"]
