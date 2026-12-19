# ReelRadar

[![CI](https://github.com/Khatchi/ReelRadar/actions/workflows/ci.yml/badge.svg)](https://github.com/Khatchi/ReelRadar/actions/workflows/ci.yml)

A Django REST Framework movie catalogue, rating, watchlist, and content-based recommendation API backed by PostgreSQL and The Movie Database (TMDb), built with production practices in mind.

---

## Overview and Features

ReelRadar provides a versioned REST API (`/api/v1/`) for browsing movies, tracking personal watchlists, submitting integer ratings, and receiving explainable movie recommendations.

- **TMDb-backed movie catalogue**: Browse locally cached movies with filtering, search, and ordering, retrieve movie details on demand from TMDb with 24-hour local caching, and fetch trending or genre-filtered discoveries.
- **Ratings**: Authenticated users rate movies on a `1` to `10` whole-number scale, enforced at serializer, model validator, and PostgreSQL `CheckConstraint` levels. Each movie's `average_rating` is recalculated transactionally on create, update, and delete.
- **Watchlist**: Personal per-user movie watchlists with `ForeignKey(Movie)` referential integrity and automatic TMDb lookup when adding an uncached `tmdb_id`.
- **Content-based recommendations**: Personalized rankings derived from a user's ratings and preferred genres, excluding already-rated and watchlisted movies, with a plain-English reason per movie and a trending fallback for anonymous or cold-start users.
- **Accounts and JWT authentication**: Email-based custom UUID `User` model, public registration with Django password validators, short-lived JWT access tokens (15 minutes), rotating and blacklisted refresh tokens (7 days), logout, `/api/v1/auth/me/` profile management, password change with token revocation, and per-scope rate limiting.
- **Observability and operations**: OpenAPI 3 documentation (`drf-spectacular`), a public unthrottled `/health/` database check, structured console logging with TMDb API key redaction, Docker/Compose setup, `Makefile`, and GitHub Actions CI.

---

## Origin

ReelRadar began as my solo ALX Backend Engineering capstone project (tagged `v1.0.0`). It was subsequently rebuilt incrementally into a maintainable portfolio codebase. Key changes documented in the Git history include:

- Splitting a single `movies` app into three focused apps (`accounts`, `movies`, `recommendations`) with `AUTH_USER_MODEL = "accounts.User"` and tracked migrations.
- Fixing runtime crash bugs (`DEBUG` boolean parsing, invalid integer-status raises, nullable TMDb fields, missing HTTP timeouts).
- Adding a full account and JWT lifecycle (public registration, refresh rotation and blacklisting, logout, password change, and DRF throttling).
- Eliminating IDOR vulnerabilities with owner-only querysets and object-level permissions, and migrating `Rating` and `Watchlist` from raw `tmdb_id` integers to `ForeignKey(Movie)` via a safe three-step migration.
- Adding `1..10` rating constraints, transactional `average_rating` recalculation, global pagination, `django-filter` filtering/search/ordering, `/api/v1/` versioning, a unified JSON error envelope, and bounded `urllib3.Retry` resilience on TMDb calls.
- Replacing the original trending-only recommendation endpoint with a pure content-based recommendation service.
- Replacing `drf-yasg` with `drf-spectacular` (OpenAPI 3), adding `/health/`, structured logging, `ruff`, `pip-audit` dependency patches, Gunicorn/WhiteNoise, Docker, `Makefile`, and GitHub Actions CI.
- Building a 103-test automated suite with mocked TMDb calls and a hard no-network guard.

---

## Architecture

### Apps and Responsibilities

| App / Module | Responsibility |
|---|---|
| `accounts` | Custom `User` model (UUID primary key, email login, `preferences` JSON), registration, JWT obtain/refresh/logout, `/me/` profile, password change, staff user management. |
| `movies` | `Movie`, `Rating`, and `Watchlist` models, `TMDbAPI` HTTP client (`movies/tmdb.py`), movie and rating services (`movies/services.py`), `django-filter` filtersets (`movies/filters.py`), ownership permissions (`movies/permissions.py`), and ViewSets. |
| `recommendations` | Stateless recommendation engine (`recommendations/services.py`) independent of DRF views, read-only serializers, and a thin `RecommendationViewSet`. |
| `movie_recommendation` | Environment-driven Django settings, `/api/v1/` URL routing, custom exception handler (`exceptions.py`), pagination (`pagination.py`), `/health/` view (`health.py`), and shared OpenAPI helpers (`schema.py`). |

### Request Flow and TMDb Client

Views stay thin: they handle HTTP parsing, permissions, and serialization, delegating business logic and external calls to `movies/services.py` and `recommendations/services.py`.

`TMDbAPI` (`movies/tmdb.py`) uses a shared `requests.Session` configured with `urllib3.util.retry.Retry`:
- **Timeout**: `10` seconds per request.
- **Retries**: Up to `2` retries (`backoff_factor=0.3`, `backoff_max=2.0`) on transient failures (`429` honoring `Retry-After`, `502`, `503`, `504`, connection and read errors). `404` and other `4xx` responses are never retried.
- **Secret redaction**: Error logs and raised `TMDbError` exceptions record only the endpoint path and status/error type, never query parameters or `TMDB_API_KEY`.

### Caching Strategy

Freshness is defined in one place (`MOVIE_CACHE_TTL = timedelta(hours=24)` in `movies/tmdb.py`):
- **PostgreSQL (`Movie.cached_at`)** is the single cache and persistence layer for individual movies (`get_or_fetch_movie()`).
- **Django `CACHES` (Redis via `REDIS_URL`, or `LocMemCache` fallback)** caches ephemeral TMDb list and lookup responses (`tmdb:trending:{window}`, normalized `tmdb:discover:{sorted_unique_ids}`, `tmdb:genres:movie`, `tmdb:recommendations:{tmdb_id}`) for 24 hours, and per-user recommendation payloads for 10 minutes (`USER_REC_CACHE_TTL_SECONDS = 600`) using an atomic per-user version key invalidated whenever the user changes a rating or watchlist entry.
  - When `REDIS_URL` is set (configured automatically in `docker-compose.yml`), Django's built-in `RedisCache` shares cache entries and DRF throttle counters across all Gunicorn workers.
  - When `REDIS_URL` is unset (local dev without Docker), `CACHES` falls back to `LocMemCache`.

### Recommendation Algorithm

Implemented in `recommendations/services.py`:

1. **Taste profile**: Ratings of `7` to `10` add `+(rating - 5)` to each of the movie's genres; ratings of `1` to `4` subtract `(6 - rating)`; ratings of `5` and `6` are neutral. Any genres listed in `User.preferences["genres"]` receive a boost (`PREFERENCE_GENRE_BOOST = 2.0`).
2. **Eligibility and cold start**: Authenticated users with at least `3` ratings (`MIN_RATINGS_FOR_PERSONALIZATION = 3`) or non-empty `User.preferences["genres"]` receive personalized recommendations (`source: "personalized"`). Anonymous users and cold-start users receive trending movies (`source: "popular"`), with rated and watchlisted movies still excluded for authenticated users.
3. **Candidate generation (capped)**: Up to `3` top-rated seed movies (`>= 7`) query TMDb `/movie/{id}/recommendations` and up to `1` call queries TMDb `/discover/movie` for the user's top `3` positive genres, bounded by `MAX_TMDB_CALLS_PER_REQUEST = 5`. On an upstream `TMDbError`, personalized calls abort early and degrade to the trending fallback.
4. **Exclusion and deterministic scoring**: Already-rated and watchlisted movies are removed. Remaining candidates are scored using named weights summing to `1.0`:
   - `WEIGHT_GENRE_AFFINITY = 0.50` (clamped to `[-1.0, 1.0]` so disliked genres penalize candidates)
   - `WEIGHT_VOTE_AVERAGE = 0.25`
   - `WEIGHT_POPULARITY = 0.15`
   - `WEIGHT_SEED_BONUS = 0.10`
5. **Explainability**: Each item includes a short `reason` (for example, `"Because you rated Fight Club highly"`, `"Popular in Drama, a genre you rate highly"`, `"Matches your preferred genre: Science Fiction"`, or `"Trending now"`).

---

## API Overview

### Endpoints

| Method | Path | Access | Summary |
|---|---|---|---|
| `GET` | `/health/` | Public (unthrottled) | Check API, database, and cache health |
| `POST` | `/api/v1/auth/register/` | Public (auth throttle) | Register a new user account |
| `POST` | `/api/v1/token/` | Public (auth throttle) | Obtain JWT access and refresh tokens |
| `POST` | `/api/v1/token/refresh/` | Public (auth throttle) | Refresh access token and rotate refresh token |
| `POST` | `/api/v1/auth/logout/` | Authenticated | Blacklist a refresh token to log out |
| `GET`, `PATCH` | `/api/v1/auth/me/` | Authenticated | Retrieve or update own safe profile fields |
| `POST` | `/api/v1/auth/password/change/` | Authenticated | Change password and revoke existing refresh tokens |
| `GET`, `POST`, `PUT`, `PATCH`, `DELETE` | `/api/v1/users/`, `/api/v1/users/{user_id}/` | Authenticated (create/delete staff-only) | Manage own profile or administer all users (staff) |
| `GET` | `/api/v1/movies/`, `/api/v1/movies/{tmdb_id}/` | Public | List cached movies or retrieve details from cache/TMDb |
| `GET` | `/api/v1/movies/trending/` | Public | List trending movies from TMDb (`?time_window=day\|week`) |
| `GET` | `/api/v1/movies/discover/` | Public | Discover movies from TMDb by genre IDs (`?genres=28,12`) |
| `GET`, `POST`, `PUT`, `PATCH`, `DELETE` | `/api/v1/ratings/`, `/api/v1/ratings/{id}/` | Owner or staff | Manage movie ratings (`1..10` integer) |
| `GET`, `POST`, `PUT`, `PATCH`, `DELETE` | `/api/v1/watchlist/`, `/api/v1/watchlist/{id}/` | Owner or staff | Manage movie watchlist entries |
| `GET` | `/api/v1/recommendations/` | Public (personalized when authenticated) | Get personalized or trending recommendations (`?limit=1..20`) |

### Error Response Format

All API errors return a single JSON envelope via `movie_recommendation/exceptions.py`:

```json
{
  "error": {
    "code": "validation_error",
    "message": "Invalid input.",
    "details": {
      "rating": ["Ensure this value is less than or equal to 10."]
    }
  }
}
```

Unexpected `500` errors are logged server-side and return `{"error": {"code": "internal_server_error", "message": "An unexpected error occurred.", "details": null}}` without exposing internals.

### Pagination, Filtering, Search, and Ordering

- **Pagination**: `PageNumberPagination` (`page_size=20`, configurable via `?page_size=N` up to `max_page_size=100`) returning `{"count", "next", "previous", "results"}`.
- **Movies (`/api/v1/movies/`)**: Filter by `genre`, `release_year_min`, `release_year_max`, `min_rating`; search by `search` (title); order by `popularity`, `release_year`, `average_rating`.
- **Ratings (`/api/v1/ratings/`)**: Filter by `tmdb_id`, `min_rating`, `max_rating`; order by `rating`, `timestamp`.
- **Watchlist (`/api/v1/watchlist/`)**: Filter by `tmdb_id`; order by `added_at`.

### OpenAPI Documentation

- `GET /swagger/` — Swagger UI (with Bearer JWT Authorize support)
- `GET /redoc/` — ReDoc UI
- `GET /api/schema/` — OpenAPI 3 schema

When `DEBUG=True`, docs are publicly accessible. When `DEBUG=False`, docs require an authenticated staff user (`DocsAccessPermission`).

---

## Getting Started

### Prerequisites

- Python `3.12`
- PostgreSQL `16` (or compatible)
- A TMDb v3 API key (available from the [TMDb API documentation](https://developer.themoviedb.org/docs/getting-started))

### Local Setup

1. Create a virtual environment and install dependencies:
   ```bash
   make venv
   make install
   ```
2. Create `.env` from `.env.example` and fill in your local values:
   ```bash
   make env
   ```
3. Run migrations, create a superuser, and start the dev server:
   ```bash
   make migrate
   make superuser
   make run
   ```

### Environment Variables

| Variable | Required | Description |
|---|---|---|
| `SECRET_KEY` | Yes | Django cryptographic secret key. |
| `DEBUG` | No (`False`) | Parsed as boolean (`True` for local development, `False` otherwise). |
| `ALLOWED_HOSTS` | When `DEBUG=False` | Comma-separated hostnames (defaults to `localhost,127.0.0.1` when `DEBUG=True`). |
| `DB_NAME` | Yes | PostgreSQL database name. |
| `DB_USER` | Yes | PostgreSQL username (`CREATEDB` required to run tests). |
| `DB_PASSWORD` | Yes | PostgreSQL password. |
| `DB_HOST` | Yes | PostgreSQL host (`docker-compose.yml` overrides this to `db`). |
| `DB_PORT` | Yes | PostgreSQL port (`docker-compose.yml` overrides this to `5432`). |
| `TMDB_API_KEY` | Yes | TMDb v3 API key. |
| `REDIS_URL` | No | Optional Redis URL for shared caching and throttling (`docker-compose.yml` sets `redis://redis:6379/1`; falls back to `LocMemCache` when unset). |
| `SECURE_SSL_REDIRECT`, `SESSION_COOKIE_SECURE`, `CSRF_COOKIE_SECURE`, `SECURE_HSTS_SECONDS` | No | Production HTTPS security flags (automatically hardened when `DEBUG=False`). |
| `SECURE_HSTS_INCLUDE_SUBDOMAINS`, `SECURE_HSTS_PRELOAD` | No (`False`) | Optional HSTS flags, kept `False` by default. |
| `USE_X_FORWARDED_PROTO`, `CSRF_TRUSTED_ORIGINS` | No | Reverse-proxy HTTPS and CSRF origin settings. |

### Docker Setup

See [docs/docker.md](docs/docker.md) for full details. Quick commands using the `Makefile`:

```bash
make up             # Build and start Postgres + Gunicorn API (runs migrations on startup)
make docker-test    # Run the test suite inside the web container
make logs           # Tail container logs
make down           # Stop containers (preserves database volume)
```

---

## Testing and Quality

The test suite contains **106 automated tests** (`APITestCase`, `TestCase`, and `TransactionTestCase`) with all TMDb calls mocked and a hard `requests.Session.request` guard that fails any test attempting real network I/O.

```bash
make test              # Run all 106 tests against a temporary PostgreSQL test database
make lint              # Run ruff linter (E, F, I, W, B, UP, DJ)
make audit             # Run pip-audit on requirements.txt
make schema            # Validate OpenAPI 3 schema with --fail-on-warn
make migrations-check  # Verify no uncreated model migrations exist
make ci                # Run all CI checks locally in sequence
```

GitHub Actions (`.github/workflows/ci.yml`) runs `ruff`, `manage.py check`, `makemigrations --check --dry-run`, `spectacular --validate --fail-on-warn`, `pip-audit -r requirements.txt`, and `manage.py test -v 2` against a PostgreSQL 16 service container on every push and pull request to `main`.

---

## Known Limitations

- **Local fallback uses `LocMemCache`**: When `REDIS_URL` is unset (local development without Docker), `CACHES` falls back to in-process `LocMemCache`, which is not shared across multiple Gunicorn workers. Set `REDIS_URL` (enabled automatically in `docker-compose.yml`) for multi-worker deployments.
- **Content-based recommendations only**: Collaborative filtering is intentionally omitted because it requires a dense multi-user rating matrix.
- **External TMDb dependency**: Movie metadata, trending, discovery, and recommendation candidates depend on TMDb availability and API rate limits.
- **API only**: There is no frontend application in this repository.
- **Not load-tested or deployed**: The project is built with production practices in mind, but has not been load-tested or deployed to a public hosting environment.

---

## Roadmap

- Verify live container build and `/health/` smoke test in a Docker-enabled environment.
- Add `django-cors-headers` configuration when pairing with a frontend client.
- Introduce collaborative or hybrid recommendation scoring once multi-user rating volume supports it.

---

## Author

- **Name**: Solomon Ngwu
- **GitHub**: https://github.com/Khatchi/ReelRadar
- **LinkedIn**: https://www.linkedin.com/in/solomonngwu
