# ReelRadar — Definition of Done Gap Report

This report audits the current codebase against the 9-point Definition of Done established at the start of the rebuild. Every status is grounded in the real files and line numbers as of Stage 8.

---

## Summary Table

| # | Area | Status | Notes |
|---|---|---|---|
| 1 | Project structure | **Met** | 3 apps (`accounts`, `movies`, `recommendations`), thin views, service layer, resilient TMDb client, env-driven settings. |
| 2 | API design | **Met** | `/api/v1/` versioning, unified error envelope, pagination, filtering/search/ordering, correct status codes. |
| 3 | Security | **Met** | IDOR fixed, read-only server fields, registration + password validation, rotating/blacklisted JWT, logout, throttling, safe `DEBUG`, production flags, key redaction. |
| 4 | Data model | **Met** | `ForeignKey(Movie)` with safe 3-step backfill migration, `1..10` integer bounds (`CheckConstraint` + validators + serializer), `UniqueConstraint`, transactional aggregates. |
| 5 | Recommendation logic | **Met** | Pure content-based engine in `recommendations/services.py`, named weights, reasons, rated/watchlisted exclusion, cold-start fallback, per-user versioned cache, call cap. |
| 6 | Caching | **Met** | Env-driven Redis (`REDIS_URL` -> Django `RedisCache`, shared across Gunicorn workers in Docker Compose) with `LocMemCache` fallback, normalized keys, atomic version invalidation, single 24h TTL. |
| 7 | Tests | **Met** | 106 passing tests, hard no-network guard, mocked TMDb, 0 `expectedFailure` remaining. |
| 8 | Tooling and ops | **Partly met** | All files, CI, `Makefile`, `ruff`, `pip-audit` (0 vulns), OpenAPI 3 (0 warnings), `/health/`, logging, Gunicorn/WhiteNoise are in place; live Docker smoke test is pending Docker Desktop WSL 2 integration. |
| 9 | Documentation | **Met** | Accurate `README.md`, `docs/docker.md`, `.env.example`, and this gap report. |

---

## Detailed Evidence by Category

### 1. Project Structure — Met
- Three focused Django apps registered in `movie_recommendation/settings.py:51-53` (`accounts`, `movies`, `recommendations`).
- Environment-driven settings in `movie_recommendation/settings.py:21-39, 108-117, 162-177`.
- Thin views delegating business logic and external HTTP calls to `movies/services.py` and `recommendations/services.py`.
- Resilient TMDb client with 10-second timeout, `urllib3.Retry` backoff, error mapping, and API key redaction in `movies/tmdb.py:29-76`.

### 2. API Design — Met
- Versioned under `/api/v1/` with `v1` URL namespace in `movie_recommendation/urls.py:29-39`.
- Consistent JSON error envelope `{"error": {"code", "message", "details"}}` for all handled and unhandled errors in `movie_recommendation/exceptions.py:32-78` (registered at `movie_recommendation/settings.py:80`).
- Global pagination (`page_size=20`, `max_page_size=100`) in `movie_recommendation/pagination.py:4-7` and `movie_recommendation/settings.py:74`.
- Filtering, search, and ordering via `django-filter` in `movies/filters.py:6-36` and `movies/views.py:29-32, 99-101, 136-138`.
- *Minor gap*: `MovieViewSet.trending` and `MovieViewSet.discover` (`movies/views.py:53-93`) return up to 20 items as a flat list rather than a paginated envelope.

### 3. Security — Met
- Object-level ownership (`IsOwnerOrAdmin`) and user-scoped `get_queryset()` on `RatingViewSet` and `WatchlistViewSet` in `movies/permissions.py:19-26` and `movies/views.py:103-108, 140-145`.
- Read-only server-controlled fields: `user` on `RatingSerializer`/`WatchlistSerializer` (`movies/serializers.py:39, 71`), `is_active` for non-staff on `UserSerializer` (`accounts/serializers.py:31-36`), safe fields only on `CurrentUserSerializer` (`accounts/serializers.py:87-103`).
- Public registration with `validate_password` in `accounts/serializers.py:57-83` and `accounts/views.py:59-64`.
- JWT 15-minute access tokens, 7-day rotating & blacklisted refresh tokens in `movie_recommendation/settings.py:49, 183-191`; logout blacklisting in `accounts/views.py:67-82`; password change revoking all `OutstandingToken`s in `accounts/views.py:96-111`.
- Throttling (`anon: 60/minute`, `user: 120/minute`, `auth: 10/minute`) in `movie_recommendation/settings.py:63-73`, `accounts/auth.py:24, 31`, `accounts/views.py:64`.
- Safe `DEBUG = env.bool('DEBUG', default=False)` in `movie_recommendation/settings.py:31`, env-driven production security headers in `movie_recommendation/settings.py:169-177`, unused `TokenAuthentication` removed (`movie_recommendation/settings.py:59-62`), and TMDb API key excluded from logs/errors (`movies/tmdb.py:62-76`).

### 4. Data Model — Met
- `Rating.rating` integer `1..10` enforced via `PositiveSmallIntegerField` + validators + PostgreSQL `CheckConstraint` in `movies/models.py:54-56, 78-81` and `movies/serializers.py:29`.
- `UniqueConstraint` replacing deprecated `unique_together` in `movies/models.py:74-77, 120-123`.
- Nullable `Movie.release_year` in `movies/models.py:14` and null-safe string coalescing in `movies/services.py:58-62`.
- `ForeignKey(Movie)` on `Rating` and `Watchlist` (`movies/models.py:48-52, 106-110`) backed by safe 3-step migrations (`movies/migrations/0003_add_nullable_movie_fk.py`, `0004_backfill_movie_fk.py`, `0005_finalize_movie_fk_and_constraints.py`).
- Transactional `Avg`/`Count` recalculation of `Movie.average_rating` on create, update, and delete in `movies/services.py:114-125` and `movies/views.py:110-128`.
- *Minor gap*: `accounts/models.py:16` keeps `phone_number = models.CharField(max_length=15, blank=True, null=True)` (`DJ001` ignored in `pyproject.toml:8`) and explicit `username_idx`/`email_idx` (`accounts/models.py:40-41`) are redundant with unique constraints on PostgreSQL.

### 5. Recommendation Logic — Met
- Pure service module in `recommendations/services.py:1-319` independent of DRF views.
- Taste profile (`build_taste_profile`, lines 73–129), deterministic scoring with named weights (`score_candidate`, lines 132–166), exclusion of rated and watchlisted movies (lines 84, 255, 275), cold-start and anonymous popularity fallback (`_popularity_fallback`, lines 191–232), 5-call cap (`MAX_TMDB_CALLS_PER_REQUEST = 5`, lines 21, 240–279), early degradation on `TMDbError` (lines 250–252), and versioned per-user cache invalidation (lines 58–70, called from `movies/views.py:114, 120, 128, 149, 154`).

### 6. Caching — Met
- Env-driven `CACHES` in `movie_recommendation/settings.py:296-318`: uses Django's built-in `RedisCache` (`KEY_PREFIX='reelradar'`, 2s socket timeouts) when `REDIS_URL` is set (automatically enabled via `redis:7-alpine` in `docker-compose.yml`), falling back to `LocMemCache` when unset for local dev/tests.
- Single 24-hour TTL (`MOVIE_CACHE_TTL` in `movies/tmdb.py:18-19`), normalized discover keys (`normalize_discover_cache_key` in `movies/tmdb.py:22-26`), atomic version-key invalidation (`cache.add` + `cache.incr` in `recommendations/services.py:64-72`), and clear separation between PostgreSQL individual movie caching and Django cache for list/genre/recommendation payloads.

### 7. Tests — Met
- 106 passing tests (`0` failures, `0` errors, `0` `expectedFailure`) across `movie_recommendation/tests.py`, `accounts/tests.py`, `movies/tests/test_movies.py`, `movies/tests/test_ratings_watchlist.py`, `movies/tests/test_migrations.py`, and `recommendations/tests.py`.
- Hard no-network guard in `movie_recommendation/testing.py:26-30` (`requests.Session.request` patched) and explicit `LocMemCache` override in `BaseAPITestCase` so tests never require a running Redis server.

### 8. Tooling and Ops — Partly Met
- **Met**: Extended `ruff` config (`pyproject.toml`), pinned UTF-8 `requirements.txt` & `requirements-dev.txt`, `pip-audit` passing with 0 known vulnerabilities (Django `5.2.20` LTS, DRF `3.18.2`, `requests` `2.33.0`), `drf-spectacular` OpenAPI 3 validated with `--fail-on-warn` (0 warnings, 0 errors), `/health/` endpoint (`movie_recommendation/health.py`), structured console `LOGGING` (`movie_recommendation/settings.py:209-251`), `Dockerfile`, `docker-entrypoint.sh`, `.dockerignore`, `docker-compose.yml`, `.github/workflows/ci.yml`, `Makefile`, Gunicorn, and WhiteNoise.
- **Not yet verified live**: Running `docker compose up --build` and executing `/health/` + `manage.py test` inside the container was blocked locally because Docker Desktop WSL 2 integration was not enabled in this WSL distro.

### 9. Documentation — Met
- `README.md` accurately documents the real stack, origin, architecture, recommendation algorithm, endpoints, setup, testing, and limitations.
- `.env.example`, `docs/docker.md`, and `docs/GAP_REPORT.md` are all present and aligned with the implementation.

---

## Top 4 Remaining Improvements

1. **Run the live Docker smoke test**: Enable Docker Desktop WSL 2 integration (or run in a Docker-enabled environment) and verify `make up`, `curl http://localhost:8000/health/` (verifying both PostgreSQL and Redis), `make docker-test`, and `make down`.
2. **Add CORS configuration when pairing a frontend**: Install and configure `django-cors-headers` with env-driven `CORS_ALLOWED_ORIGINS` once a browser frontend consumes `/api/v1/`.
3. **Standardize pagination on custom movie list actions**: Optionally paginate `MovieViewSet.trending` and `MovieViewSet.discover` so every list endpoint returns the same `{"count", "next", "previous", "results"}` shape.
4. **Clean up minor legacy model metadata**: Convert `accounts.User.phone_number` from `null=True` to `default=""` (removing the `DJ001` ignore in `pyproject.toml`) and drop the redundant explicit `username_idx`/`email_idx` indexes in a future migration.
