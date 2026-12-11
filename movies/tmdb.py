import logging
from datetime import timedelta
from typing import Any
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)


class TMDbError(Exception):
    """Raised when a TMDb API request fails or returns an invalid response."""


class TMDbNotFoundError(TMDbError):
    """Raised when the requested resource does not exist on TMDb."""


MOVIE_CACHE_TTL = timedelta(hours=24)
MOVIE_CACHE_TTL_SECONDS = int(MOVIE_CACHE_TTL.total_seconds())


def normalize_discover_cache_key(genre_ids: list[int] | None) -> str:
    """Return a deterministic cache key for discover queries."""
    if not genre_ids:
        return "tmdb:discover:all"
    normalized = "_".join(str(gid) for gid in sorted(set(genre_ids)))
    return f"tmdb:discover:{normalized}"


def build_tmdb_session(*, backoff_factor: float = 0.3) -> requests.Session:
    """Build a requests.Session configured with bounded retries for transient errors."""
    retry = Retry(
        total=2,
        connect=2,
        read=2,
        status=2,
        backoff_factor=backoff_factor,
        backoff_max=2.0,
        status_forcelist=(429, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        respect_retry_after_header=True,
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session = requests.Session()
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session


class TMDbAPI:
    """Client for interacting with The Movie Database (TMDb) v3 API."""

    BASE_URL = "https://api.themoviedb.org/3"
    REQUEST_TIMEOUT = 10
    _session: requests.Session | None = None

    @classmethod
    def _get_session(cls) -> requests.Session:
        if cls._session is None:
            cls._session = build_tmdb_session()
        return cls._session

    @classmethod
    def _get(cls, url: str, params: dict[str, Any]) -> dict[str, Any]:
        endpoint = urlparse(url).path
        try:
            response = cls._get_session().get(
                url,
                params=params,
                timeout=cls.REQUEST_TIMEOUT,
            )
            if response.status_code == 404:
                raise TMDbNotFoundError(f"Resource not found on TMDb ({endpoint}).")
            response.raise_for_status()
            data = response.json()
        except TMDbNotFoundError:
            raise
        except requests.HTTPError as exc:
            status_code = exc.response.status_code if exc.response is not None else "unknown"
            logger.error("TMDb HTTP error endpoint=%s status=%s", endpoint, status_code)
            raise TMDbError(f"TMDb request failed ({endpoint}, status={status_code}).") from None
        except requests.RequestException as exc:
            logger.error(
                "TMDb request error endpoint=%s error_type=%s",
                endpoint,
                type(exc).__name__,
            )
            raise TMDbError(f"TMDb request failed ({endpoint}, {type(exc).__name__}).") from None
        except ValueError:
            logger.error("TMDb invalid JSON response endpoint=%s", endpoint)
            raise TMDbError(f"Invalid JSON response from TMDb ({endpoint}).") from None

        if not isinstance(data, dict):
            logger.error("TMDb unexpected payload type endpoint=%s", endpoint)
            raise TMDbError("Unexpected response format from TMDb.")
        return data

    @staticmethod
    def get_movie_details(tmdb_id: int) -> dict[str, Any]:
        """Fetch movie details from TMDb (cached in PostgreSQL by movies.services)."""
        url = f"{TMDbAPI.BASE_URL}/movie/{tmdb_id}"
        params = {
            'api_key': settings.TMDB_API_KEY,
            'language': 'en-US',
        }
        return TMDbAPI._get(url, params)

    @staticmethod
    def get_trending_movies(time_window: str = 'day') -> list[dict[str, Any]]:
        """Fetch trending movies from TMDb (cached in Django cache for 24h)."""
        cache_key = f"tmdb:trending:{time_window}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        url = f"{TMDbAPI.BASE_URL}/trending/movie/{time_window}"
        params = {
            'api_key': settings.TMDB_API_KEY,
            'language': 'en-US',
        }

        payload = TMDbAPI._get(url, params)
        results = payload.get('results')
        if not isinstance(results, list):
            raise TMDbError("Missing 'results' list in TMDb trending response.")

        cache.set(cache_key, results, MOVIE_CACHE_TTL_SECONDS)
        return results

    @staticmethod
    def discover_movies(genre_ids: list[int] | None = None) -> list[dict[str, Any]]:
        """Discover movies by genre IDs from TMDb (cached in Django cache for 24h)."""
        cache_key = normalize_discover_cache_key(genre_ids)
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        url = f"{TMDbAPI.BASE_URL}/discover/movie"
        params: dict[str, Any] = {
            'api_key': settings.TMDB_API_KEY,
            'language': 'en-US',
        }

        if genre_ids:
            params['with_genres'] = ','.join(str(gid) for gid in sorted(set(genre_ids)))

        payload = TMDbAPI._get(url, params)
        results = payload.get('results')
        if not isinstance(results, list):
            raise TMDbError("Missing 'results' list in TMDb discover response.")

        cache.set(cache_key, results, MOVIE_CACHE_TTL_SECONDS)
        return results

    @staticmethod
    def get_movie_genres() -> dict[int, str]:
        """Fetch and cache the TMDb genre ID-to-name mapping for 24h."""
        cache_key = "tmdb:genres:movie"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        url = f"{TMDbAPI.BASE_URL}/genre/movie/list"
        params = {
            'api_key': settings.TMDB_API_KEY,
            'language': 'en-US',
        }

        payload = TMDbAPI._get(url, params)
        raw_genres = payload.get('genres')
        if not isinstance(raw_genres, list):
            raise TMDbError("Missing 'genres' list in TMDb genres response.")

        genre_map = {
            int(g['id']): g['name']
            for g in raw_genres
            if isinstance(g, dict) and 'id' in g and isinstance(g.get('name'), str)
        }
        cache.set(cache_key, genre_map, MOVIE_CACHE_TTL_SECONDS)
        return genre_map

    @staticmethod
    def get_movie_recommendations(tmdb_id: int) -> list[dict[str, Any]]:
        """Fetch TMDb recommendations for a movie (cached in Django cache for 24h)."""
        cache_key = f"tmdb:recommendations:{tmdb_id}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

        url = f"{TMDbAPI.BASE_URL}/movie/{tmdb_id}/recommendations"
        params = {
            'api_key': settings.TMDB_API_KEY,
            'language': 'en-US',
        }

        payload = TMDbAPI._get(url, params)
        results = payload.get('results')
        if not isinstance(results, list):
            raise TMDbError("Missing 'results' list in TMDb recommendations response.")

        cache.set(cache_key, results, MOVIE_CACHE_TTL_SECONDS)
        return results
