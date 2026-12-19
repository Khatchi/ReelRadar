# Running ReelRadar with Docker

## First Run

1. Create a `.env` file from the template (never commit `.env`):
   ```bash
   cp .env.example .env
   ```
   Fill in `SECRET_KEY`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, and `TMDB_API_KEY`.
   You do **not** need to change `DB_HOST` or `DB_PORT` for Docker — `docker-compose.yml` overrides them to `db` and `5432` inside the container network.

2. Build and start PostgreSQL, Redis, and the API:
   ```bash
   docker compose up --build
   ```
   Migrations run automatically on startup via `docker-entrypoint.sh`.

3. Verify the API, database, and Redis cache are healthy:
   ```bash
   curl http://localhost:8000/health/
   ```
   Expected response: `{"status":"ok","database":"ok","cache":"ok"}`.

## Common Tasks

- **Create a superuser**:
  ```bash
  docker compose exec web python manage.py createsuperuser
  ```
- **Run the test suite inside the container**:
  ```bash
  docker compose exec web python manage.py test -v 2
  ```
- **Open a Django shell**:
  ```bash
  docker compose exec web python manage.py shell
  ```
- **Stop containers (preserving database volume)**:
  ```bash
  docker compose down
  ```
- **Stop containers and wipe the database volume (destructive)**:
  ```bash
  docker compose down -v
  ```

## Multi-Worker Caching

`docker-compose.yml` starts a `redis:7-alpine` container (`--maxmemory 64mb --maxmemory-policy allkeys-lru`, no disk volume) and sets `REDIS_URL=redis://redis:6379/1` on the `web` service, so cache entries and DRF throttle counters are shared across all Gunicorn workers. When running locally outside Docker without `REDIS_URL`, Django falls back to `LocMemCache`.
