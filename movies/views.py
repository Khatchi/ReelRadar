import logging

import requests
from django.db.models import Avg
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from movies.models import Movie, Rating, Watchlist
from movies.permissions import IsOwnerOrAdmin, MovieAccessPermission
from movies.serializers import MovieSerializer, RatingSerializer, WatchlistSerializer
from movies.services import extract_release_year, get_or_fetch_movie
from movies.tmdb import TMDbAPI, TMDbError

logger = logging.getLogger(__name__)


class MovieViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only ViewSet for movies cached locally and fetched from TMDb."""

    queryset = Movie.objects.all()
    serializer_class = MovieSerializer
    lookup_field = 'tmdb_id'
    permission_classes = [MovieAccessPermission]

    def get_object(self) -> Movie:
        raw_tmdb_id = self.kwargs.get('tmdb_id')
        try:
            tmdb_id = int(raw_tmdb_id)
        except (ValueError, TypeError):
            logger.warning("Invalid TMDb ID format: %s", raw_tmdb_id)
            raise NotFound("Invalid TMDb ID format.")
        return get_or_fetch_movie(tmdb_id)

    @action(detail=False, methods=['get'])
    def trending(self, request) -> Response:
        """Get trending movies from TMDb."""
        try:
            time_window = request.query_params.get('time_window', 'day')
            if time_window not in ['day', 'week']:
                time_window = 'day'

            movies_data = TMDbAPI.get_trending_movies(time_window)

            movies = []
            for movie_data in movies_data[:20]:
                movie, _ = Movie.objects.update_or_create(
                    tmdb_id=movie_data['id'],
                    defaults={
                        'title': movie_data.get('title') or '',
                        'release_year': extract_release_year(movie_data.get('release_date')),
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
    def discover(self, request) -> Response:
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

            movies = []
            for movie_data in movies_data[:20]:
                movie, _ = Movie.objects.update_or_create(
                    tmdb_id=movie_data['id'],
                    defaults={
                        'title': movie_data.get('title') or '',
                        'release_year': extract_release_year(movie_data.get('release_date')),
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


class RatingViewSet(viewsets.ModelViewSet):
    """ViewSet for managing the authenticated user's movie ratings."""

    serializer_class = RatingSerializer
    permission_classes = [IsOwnerOrAdmin]

    def get_queryset(self):
        qs = Rating.objects.select_related('movie', 'user')
        if self.request.user.is_staff:
            return qs.all()
        return qs.filter(user=self.request.user)

    def perform_create(self, serializer) -> None:
        rating = serializer.save()
        avg_rating = (
            Rating.objects.filter(movie_id=rating.movie_id).aggregate(Avg('rating'))['rating__avg']
            or 0.0
        )
        Movie.objects.filter(tmdb_id=rating.movie_id).update(average_rating=avg_rating)


class WatchlistViewSet(viewsets.ModelViewSet):
    """ViewSet for managing the authenticated user's watchlist."""

    serializer_class = WatchlistSerializer
    permission_classes = [IsOwnerOrAdmin]

    def get_queryset(self):
        qs = Watchlist.objects.select_related('movie', 'user')
        if self.request.user.is_staff:
            return qs.all()
        return qs.filter(user=self.request.user)
