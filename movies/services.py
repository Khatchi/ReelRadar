import logging
from typing import Any

import requests
from django.db import transaction
from django.db.models import Avg, Count
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound

from movies.models import Movie, Rating
from movies.tmdb import MOVIE_CACHE_TTL, TMDbAPI, TMDbError, TMDbNotFoundError

logger = logging.getLogger(__name__)


class ServiceUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Movie service is temporarily unavailable."
    default_code = "service_unavailable"


def extract_release_year(release_date: str | None) -> int | None:
    """Extract the 4-digit year from a TMDb YYYY-MM-DD release_date string."""
    if not release_date:
        return None
    try:
        return int(release_date[:4])
    except (ValueError, TypeError):
        return None


def get_genre_map() -> dict[int, str]:
    """Return cached TMDb genre ID-to-name mapping, degrading gracefully on error."""
    try:
        return TMDbAPI.get_movie_genres()
    except (TMDbError, requests.RequestException) as exc:
        logger.warning("Could not fetch TMDb genre map: %s", exc)
        return {}


def _extract_genre_names(
    movie_data: dict[str, Any],
    genre_map: dict[int, str] | None = None,
) -> list[str]:
    if isinstance(movie_data.get('genres'), list):
        return [
            g['name']
            for g in movie_data['genres']
            if isinstance(g, dict) and isinstance(g.get('name'), str)
        ]
    if genre_map and isinstance(movie_data.get('genre_ids'), list):
        return [genre_map[gid] for gid in movie_data['genre_ids'] if gid in genre_map]
    return []


def upsert_movie_from_tmdb(
    movie_data: dict[str, Any],
    *,
    genre_map: dict[int, str] | None = None,
) -> Movie:
    """Insert or update a local Movie record from a TMDb detail or list payload."""
    defaults: dict[str, Any] = {
        'title': movie_data.get('title') or '',
        'release_year': extract_release_year(movie_data.get('release_date')),
        'overview': movie_data.get('overview') or '',
        'poster_path': movie_data.get('poster_path') or '',
        'popularity': movie_data.get('popularity') or 0.0,
    }
    genres = _extract_genre_names(movie_data, genre_map=genre_map)
    if genres or 'genres' in movie_data:
        defaults['genres'] = genres

    movie, created = Movie.objects.update_or_create(
        tmdb_id=movie_data['id'],
        defaults=defaults,
    )
    logger.info("%s movie: %s", "Created" if created else "Updated", movie.title)
    return movie


def get_or_fetch_movie(tmdb_id: int) -> Movie:
    """
    Return a Movie from the local DB cache if updated within MOVIE_CACHE_TTL;
    otherwise fetch from TMDb, cache it locally, and return it.
    """
    cache_threshold = timezone.now() - MOVIE_CACHE_TTL
    movie = Movie.objects.filter(
        tmdb_id=tmdb_id,
        cached_at__gte=cache_threshold,
    ).first()
    if movie:
        return movie

    try:
        tmdb_data = TMDbAPI.get_movie_details(tmdb_id)
    except TMDbNotFoundError:
        logger.info("Movie %s not found on TMDb", tmdb_id)
        raise NotFound("Movie not found.") from None
    except (TMDbError, requests.RequestException) as exc:
        logger.error("TMDb API error for movie %s: %s", tmdb_id, exc)
        raise ServiceUnavailable("Failed to fetch movie data from TMDb.") from None

    if not isinstance(tmdb_data, dict) or not tmdb_data.get('title'):
        logger.error("Unexpected TMDb payload for movie %s", tmdb_id)
        raise ServiceUnavailable("Received an unexpected response from the movie service.")

    payload = {**tmdb_data, 'id': tmdb_id}
    return upsert_movie_from_tmdb(payload)


def recalculate_movie_average_rating(movie_id: int) -> float:
    """
    Recompute Movie.average_rating from the Rating table using DB aggregates
    inside a transaction so concurrent updates stay consistent.
    """
    with transaction.atomic():
        agg = Rating.objects.filter(movie_id=movie_id).aggregate(
            avg=Avg('rating'),
            count=Count('id'),
        )
        avg_rating = float(agg['avg']) if agg['count'] else 0.0
        Movie.objects.filter(tmdb_id=movie_id).update(average_rating=avg_rating)
        return avg_rating
