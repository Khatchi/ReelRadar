# Running ReelRadar with Docker

## First Run

1. Create a `.env` file from the template (never commit `.env`):
   ```bash
   cp .env.example .env
   ```
   Fill in `SECRET_KEY`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`, and `TMDB_API_KEY`.
   You do **not** need to change `DB_HOST` or `DB_PORT` for Docker — `docker-compose.yml` overrides them to `db` and `5432` inside the container network.

2. Build and start PostgreSQL and the API:
   ```bash
   docker compose up --build
   ```
   Migrations run automatically on startup via `docker-entrypoint.sh`.

3. Verify the API is healthy:
   ```bash
   curl http://localhost:8000/health/
   ```
   Expected response: `{"status":"ok","database":"ok"}`.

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

## Multi-Worker Caching Note

The default `CACHES` backend is `LocMemCache` (per-process memory). Because Gunicorn runs multiple worker processes, each worker maintains its own cache entries and DRF throttle counters. For multi-worker production deployments requiring shared caching or strict rate limiting, configure `CACHES` to use a shared store such as Redis.
