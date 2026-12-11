from datetime import timedelta
from typing import Any

import requests
from django.conf import settings
from django.core.cache import cache


class TMDbError(Exception):
    """Raised when a TMDb API request fails or returns an invalid response."""


class TMDbNotFoundError(TMDbError):
    """Raised when the requested resource does not exist on TMDb."""


class TMDbAPI:
    """
    Class to interact with The Movie Database (TMDb) API.
    """

    BASE_URL = "https://api.themoviedb.org/3"
    CACHE_TIMEOUT = timedelta(hours=24).total_seconds()
    REQUEST_TIMEOUT = 10

    @staticmethod
    def _get(url: str, params: dict[str, Any]) -> dict[str, Any]:
        try:
            response = requests.get(
                url,
                params=params,
                timeout=TMDbAPI.REQUEST_TIMEOUT,
            )
            if response.status_code == 404:
                raise TMDbNotFoundError("Resource not found on TMDb.")
            response.raise_for_status()
            data = response.json()
        except TMDbNotFoundError:
            raise
        except (requests.RequestException, ValueError) as exc:
            raise TMDbError("Failed to fetch data from TMDb.") from exc

        if not isinstance(data, dict):
            raise TMDbError("Unexpected response format from TMDb.")
        return data

    @staticmethod
    def get_movie_details(tmdb_id: int) -> dict[str, Any]:
        """Fetch movie details from TMDb API."""
        cache_key = f"movie_{tmdb_id}"
        cached = cache.get(cache_key)
        if cached:
            return cached

        url = f"{TMDbAPI.BASE_URL}/movie/{tmdb_id}"
        params = {
            'api_key': settings.TMDB_API_KEY,
            'language': 'en-US',
        }

        data = TMDbAPI._get(url, params)
        cache.set(cache_key, data, TMDbAPI.CACHE_TIMEOUT)
        return data

    @staticmethod
    def get_trending_movies(time_window: str = 'day') -> list[dict[str, Any]]:
        """Fetch trending movies from TMDb API."""
        cache_key = f"trending_{time_window}"
        cached = cache.get(cache_key)
        if cached:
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

        cache.set(cache_key, results, TMDbAPI.CACHE_TIMEOUT)
        return results

    @staticmethod
    def discover_movies(genre_ids: list[int] | None = None) -> list[dict[str, Any]]:
        """Discover movies based on genre IDs."""
        cache_key = f"discover_genres_{genre_ids}" if genre_ids else "discover_all"
        cached = cache.get(cache_key)
        if cached:
            return cached

        url = f"{TMDbAPI.BASE_URL}/discover/movie"
        params: dict[str, Any] = {
            'api_key': settings.TMDB_API_KEY,
            'language': 'en-US',
        }

        if genre_ids:
            params['with_genres'] = ','.join(map(str, genre_ids))

        payload = TMDbAPI._get(url, params)
        results = payload.get('results')
        if not isinstance(results, list):
            raise TMDbError("Missing 'results' list in TMDb discover response.")

        cache.set(cache_key, results, TMDbAPI.CACHE_TIMEOUT)
        return results
