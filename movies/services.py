import logging
from datetime import timedelta

import requests
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException, NotFound

from movies.models import Movie
from movies.tmdb import TMDbAPI, TMDbError, TMDbNotFoundError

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


def get_or_fetch_movie(tmdb_id: int) -> Movie:
    """
    Return a Movie from the local DB cache if updated within 24 hours;
    otherwise fetch from TMDb, cache it locally, and return it.
    """
    cache_threshold = timezone.now() - timedelta(hours=24)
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
        raise NotFound("Movie not found.")
    except (TMDbError, requests.RequestException) as exc:
        logger.error("TMDb API error for movie %s: %s", tmdb_id, exc)
        raise ServiceUnavailable("Failed to fetch movie data from TMDb.")

    if not isinstance(tmdb_data, dict) or not tmdb_data.get('title'):
        logger.error("Unexpected TMDb payload for movie %s", tmdb_id)
        raise ServiceUnavailable("Received an unexpected response from the movie service.")

    raw_genres = tmdb_data.get('genres') or []
    genres = [
        g['name']
        for g in raw_genres
        if isinstance(g, dict) and isinstance(g.get('name'), str)
    ]

    movie, created = Movie.objects.update_or_create(
        tmdb_id=tmdb_id,
        defaults={
            'title': tmdb_data.get('title') or '',
            'release_year': extract_release_year(tmdb_data.get('release_date')),
            'overview': tmdb_data.get('overview') or '',
            'poster_path': tmdb_data.get('poster_path') or '',
            'genres': genres,
            'popularity': tmdb_data.get('popularity') or 0.0,
        },
    )
    logger.info("%s movie: %s", "Created" if created else "Updated", movie.title)
    return movie
