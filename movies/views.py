import logging

import requests
from django.db import transaction
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from movies.filters import MovieFilter, RatingFilter, WatchlistFilter
from movies.models import Movie, Rating, Watchlist
from movies.permissions import IsOwnerOrAdmin, MovieAccessPermission
from movies.serializers import MovieSerializer, RatingSerializer, WatchlistSerializer
from movies.services import (
    get_genre_map,
    get_or_fetch_movie,
    recalculate_movie_average_rating,
    upsert_movie_from_tmdb,
)
from movies.tmdb import TMDbAPI, TMDbError

logger = logging.getLogger(__name__)


class MovieViewSet(viewsets.ReadOnlyModelViewSet):
    """Read-only ViewSet for movies cached locally and fetched from TMDb."""

    queryset = Movie.objects.all()
    serializer_class = MovieSerializer
    lookup_field = 'tmdb_id'
    permission_classes = [MovieAccessPermission]
    filterset_class = MovieFilter
    search_fields = ['title']
    ordering_fields = ['popularity', 'release_year', 'average_rating']
    ordering = ['-release_year']

    def get_object(self) -> Movie:
        raw_tmdb_id = self.kwargs.get('tmdb_id')
        try:
            tmdb_id = int(raw_tmdb_id)
        except (ValueError, TypeError):
            logger.warning("Invalid TMDb ID format: %s", raw_tmdb_id)
            raise NotFound("Invalid TMDb ID format.")
        return get_or_fetch_movie(tmdb_id)

    def _cache_and_serialize_tmdb_list(self, movies_data: list[dict]) -> Response:
        genre_map = get_genre_map()
        movies = [
            upsert_movie_from_tmdb(movie_data, genre_map=genre_map)
            for movie_data in movies_data[:20]
        ]
        serializer = self.get_serializer(movies, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def trending(self, request) -> Response:
        """Get trending movies from TMDb."""
        try:
            time_window = request.query_params.get('time_window', 'day')
            if time_window not in ['day', 'week']:
                time_window = 'day'
            movies_data = TMDbAPI.get_trending_movies(time_window)
            return self._cache_and_serialize_tmdb_list(movies_data)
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
            return self._cache_and_serialize_tmdb_list(movies_data)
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
    filterset_class = RatingFilter
    ordering_fields = ['rating', 'timestamp']
    ordering = ['-timestamp']

    def get_queryset(self):
        qs = Rating.objects.select_related('movie', 'user')
        if self.request.user.is_staff:
            return qs.all()
        return qs.filter(user=self.request.user)

    def perform_create(self, serializer) -> None:
        with transaction.atomic():
            rating = serializer.save()
            recalculate_movie_average_rating(rating.movie_id)

    def perform_update(self, serializer) -> None:
        with transaction.atomic():
            rating = serializer.save()
            recalculate_movie_average_rating(rating.movie_id)

    def perform_destroy(self, instance: Rating) -> None:
        movie_id = instance.movie_id
        with transaction.atomic():
            instance.delete()
            recalculate_movie_average_rating(movie_id)


class WatchlistViewSet(viewsets.ModelViewSet):
    """ViewSet for managing the authenticated user's watchlist."""

    serializer_class = WatchlistSerializer
    permission_classes = [IsOwnerOrAdmin]
    filterset_class = WatchlistFilter
    ordering_fields = ['added_at']
    ordering = ['-added_at']

    def get_queryset(self):
        qs = Watchlist.objects.select_related('movie', 'user')
        if self.request.user.is_staff:
            return qs.all()
        return qs.filter(user=self.request.user)
