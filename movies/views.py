import logging
from datetime import timedelta

import requests
from django.db.models import Avg
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, NotFound
from rest_framework.response import Response

from movies.models import Movie, Rating, Watchlist
from movies.permissions import MovieAccessPermission
from movies.serializers import MovieSerializer, RatingSerializer, WatchlistSerializer
from movies.tmdb import TMDbAPI, TMDbError, TMDbNotFoundError

# Set up logging
logger = logging.getLogger(__name__)


class ServiceUnavailable(APIException):
    status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    default_detail = "Movie service is temporarily unavailable."
    default_code = "service_unavailable"


class MovieViewSet(viewsets.ReadOnlyModelViewSet):
    """
    A ViewSet for viewing movies fetched from TMDb.
    - Uses TMDb ID as the lookup field
    - Automatically caches movie details for 24 hours
    - Handles all TMDb API interactions transparently
    """

    queryset = Movie.objects.all()
    serializer_class = MovieSerializer
    lookup_field = 'tmdb_id'
    permission_classes = [
        permissions.IsAuthenticated,
        MovieAccessPermission,
    ]

    def get_object(self):
        """
        Retrieve a movie by TMDb ID, fetching from TMDb API if not cached.
        Overrides default get_object to implement custom caching logic.
        """
        raw_tmdb_id = self.kwargs.get('tmdb_id')

        try:
            tmdb_id = int(raw_tmdb_id)
        except (ValueError, TypeError):
            logger.warning("Invalid TMDb ID format: %s", raw_tmdb_id)
            raise NotFound("Invalid TMDb ID format.")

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

        if not tmdb_data.get('genres'):
            logger.warning("No genres found for movie %s", tmdb_id)
            raise NotFound("Movie not found.")

        movie, created = Movie.objects.update_or_create(
            tmdb_id=tmdb_id,
            defaults={
                'title': tmdb_data.get('title') or '',
                'release_year': self._extract_year(tmdb_data.get('release_date')),
                'overview': tmdb_data.get('overview') or '',
                'poster_path': tmdb_data.get('poster_path') or '',
                'genres': [g['name'] for g in tmdb_data.get('genres', [])],
                'popularity': tmdb_data.get('popularity') or 0.0,
            },
        )
        logger.info("%s movie: %s", "Created" if created else "Updated", movie.title)
        return movie

    def _extract_year(self, release_date: str | None) -> int | None:
        """Helper method to extract year from release date string."""
        if not release_date:
            return None
        try:
            return int(release_date[:4])
        except (ValueError, TypeError):
            return None

    @action(detail=False, methods=['get'])
    def trending(self, request):
        """Get trending movies from TMDb."""
        try:
            time_window = request.query_params.get('time_window', 'day')
            if time_window not in ['day', 'week']:
                time_window = 'day'

            movies_data = TMDbAPI.get_trending_movies(time_window)

            # Store trending movies in database for caching
            movies = []
            for movie_data in movies_data[:20]:  # Limit to 20 movies
                movie, _ = Movie.objects.update_or_create(
                    tmdb_id=movie_data['id'],
                    defaults={
                        'title': movie_data.get('title') or '',
                        'release_year': self._extract_year(movie_data.get('release_date')),
                        'overview': movie_data.get('overview') or '',
                        'poster_path': movie_data.get('poster_path') or '',
                        'popularity': movie_data.get('popularity') or 0.0,
                    },
                )
                movies.append(movie)

            serializer = self.get_serializer(movies, many=True)
            return Response(serializer.data)

        except (TMDbError, requests.RequestException) as exc:
            logger.error("Error fetching trending movies: %s", exc)
            return Response(
                {'error': 'Failed to fetch trending movies'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    @action(detail=False, methods=['get'])
    def discover(self, request):
        """Discover movies by genre from TMDb."""
        genre_ids = request.query_params.get('genres')
        if genre_ids:
            try:
                genre_ids = [int(x.strip()) for x in genre_ids.split(',')]
            except ValueError:
                return Response(
                    {'error': 'Invalid genre IDs format'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            genre_ids = None

        try:
            movies_data = TMDbAPI.discover_movies(genre_ids)

            # Store discovered movies in database
            movies = []
            for movie_data in movies_data[:20]:  # Limit to 20 movies
                movie, _ = Movie.objects.update_or_create(
                    tmdb_id=movie_data['id'],
                    defaults={
                        'title': movie_data.get('title') or '',
                        'release_year': self._extract_year(movie_data.get('release_date')),
                        'overview': movie_data.get('overview') or '',
                        'poster_path': movie_data.get('poster_path') or '',
                        'popularity': movie_data.get('popularity') or 0.0,
                    },
                )
                movies.append(movie)

            serializer = self.get_serializer(movies, many=True)
            return Response(serializer.data)

        except (TMDbError, requests.RequestException) as exc:
            logger.error("Error discovering movies: %s", exc)
            return Response(
                {'error': 'Failed to discover movies'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

    def destroy(self, request, *args, **kwargs):
        """Allow deletion of cached movies."""
        return super().destroy(request, *args, **kwargs)


class RatingViewSet(viewsets.ModelViewSet):
    """ViewSet for managing movie ratings.
    - Requires user authentication.
    - Updates the cached movie's average_rating on create.
    """

    queryset = Rating.objects.all()

    serializer_class = RatingSerializer

    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        """Override to set the user automatically when creating a rating."""
        serializer.save(user=self.request.user)
        # Update average rating
        tmdb_id = serializer.validated_data['tmdb_id']
        avg_rating = (
            Rating.objects.filter(tmdb_id=tmdb_id).aggregate(Avg('rating'))['rating__avg'] or 0.0
        )
        Movie.objects.filter(tmdb_id=tmdb_id).update(average_rating=avg_rating)


class WatchlistViewSet(viewsets.ModelViewSet):
    """ViewSet for managing user watchlists.
    - Requires user authentication.
    - Sets the authenticated user as owner on create.
    """

    queryset = Watchlist.objects.all()
    serializer_class = WatchlistSerializer
    permission_classes = [permissions.IsAuthenticated]

    def perform_create(self, serializer):
        """
        Save the user as the owner of the watchlist item.
        """
        serializer.save(user=self.request.user)
