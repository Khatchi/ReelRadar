import logging
from datetime import timedelta

import requests
from django.db.models import Avg
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from movies.models import Movie, Rating, Recommendation, User, Watchlist
from movies.permissions import IsAuthenticatedOrReadOnlyForMovies, MovieAccessPermission
from movies.serializers import (
    MovieSerializer,
    RatingSerializer,
    RecommendationSerializer,
    UserSerializer,
    WatchlistSerializer,
)
from movies.tmdb import TMDbAPI


class UserViewSet(viewsets.ModelViewSet):
    """
    ViewSet for viewing and editing users.
    - Regular users can retrieve and update their own profile.
    - Staff users can list, create, update, and delete any user.
    """

    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]
    queryset = User.objects.all()


    def get_queryset(self):
        """
        Restrict regular users to their own profile; admins can see all users.
        """
        if self.request.user.is_staff:
            return User.objects.all()
        return User.objects.filter(user_id=self.request.user.user_id)

    def perform_create(self, serializer):
        """
        Ensure only admins can create users.
        """
        if not self.request.user.is_staff:
            raise PermissionDenied("Only admins can create users.")
        serializer.save()

    def perform_update(self, serializer):
        """
        Allow users to update their own profile; admins can update any user.
        """
        if not self.request.user.is_staff and \
            str(self.request.user.user_id) != str(self.kwargs.get('pk')):
            raise PermissionDenied("You can only update your own profile.")
        serializer.save()

    def perform_destroy(self, instance):
        """
        Ensure only admins can delete users.
        """
        if not self.request.user.is_staff:
            raise PermissionDenied("Only admins can delete users.")
        instance.delete()


# Set up logging
logger = logging.getLogger(__name__)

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
        tmdb_id = self.kwargs.get('tmdb_id')

        try:
            tmdb_id = int(tmdb_id)
        except (ValueError, TypeError):
            logger.error(f"Invalid TMDb ID format: {tmdb_id}")
            raise status.HTTP_404_NOT_FOUND("Invalid TMDb ID format")

        try:
            # Check for cached version (less than 24 hours old)
            cache_threshold = timezone.now() - timedelta(hours=24)
            movie = Movie.objects.filter(
                tmdb_id=tmdb_id,
                cached_at__gte=cache_threshold
            ).first()

            if not movie:
                # Fetch from TMDb API if not cached or cache expired
                tmdb_data = TMDbAPI.get_movie_details(tmdb_id)

                if not tmdb_data.get('genres'):
                    logger.error(f"No genres found for movie {tmdb_id}")
                    raise status.HTTP_404_NOT_FOUND("No genres found for this movie")

                # Update or create the movie record
                movie, created = Movie.objects.update_or_create(
                    tmdb_id=tmdb_id,
                    defaults={
                        'title': tmdb_data.get('title', ''),
                        'release_year': self._extract_year(tmdb_data.get('release_date')),
                        'overview': tmdb_data.get('overview', ''),
                        'poster_path': tmdb_data.get('poster_path', ''),
                        'genres': [g['name'] for g in tmdb_data.get('genres', [])],
                        'popularity': tmdb_data.get('popularity', 0.0),
                    }
                )
                logger.info(f"{'Created' if created else 'Updated'} movie: {movie.title}")

            return movie

        except requests.RequestException as e:
            logger.error(f"TMDb API error for movie {tmdb_id}: {str(e)}")
            raise status.HTTP_404_NOT_FOUND("Failed to fetch movie data from TMDb")
        except Exception as e:
            logger.error(f"Unexpected error retrieving movie {tmdb_id}: {str(e)}")
            raise status.HTTP_404_NOT_FOUND("Internal server error")

    def _extract_year(self, release_date):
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
                        'title': movie_data.get('title', ''),
                        'release_year': self._extract_year(movie_data.get('release_date')),
                        'overview': movie_data.get('overview', ''),
                        'poster_path': movie_data.get('poster_path', ''),
                        'popularity': movie_data.get('popularity', 0.0),
                    }
                )
                movies.append(movie)

            serializer = self.get_serializer(movies, many=True)
            return Response(serializer.data)

        except Exception as e:
            logger.error(f"Error fetching trending movies: {str(e)}")
            return Response(
                {'error': 'Failed to fetch trending movies'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
            )

    @action(detail=False, methods=['get'])
    def discover(self, request):
        """Discover movies by genre from TMDb."""
        try:
            genre_ids = request.query_params.get('genres')
            if genre_ids:
                try:
                    genre_ids = [int(x.strip()) for x in genre_ids.split(',')]
                except ValueError:
                    return Response(
                        {'error': 'Invalid genre IDs format'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
            else:
                genre_ids = None

            movies_data = TMDbAPI.discover_movies(genre_ids)

            # Store discovered movies in database
            movies = []
            for movie_data in movies_data[:20]:  # Limit to 20 movies
                movie, _ = Movie.objects.update_or_create(
                    tmdb_id=movie_data['id'],
                    defaults={
                        'title': movie_data.get('title', ''),
                        'release_year': self._extract_year(movie_data.get('release_date')),
                        'overview': movie_data.get('overview', ''),
                        'poster_path': movie_data.get('poster_path', ''),
                        'popularity': movie_data.get('popularity', 0.0),
                    }
                )
                movies.append(movie)

            serializer = self.get_serializer(movies, many=True)
            return Response(serializer.data)

        except Exception as e:
            logger.error(f"Error discovering movies: {str(e)}")
            return Response(
                {'error': 'Failed to discover movies'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE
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



class RecommendationViewSet(viewsets.ViewSet):
    """ViewSet for retrieving movie recommendations.
    - Fetches trending movies from TMDb and caches them in the database for 24 hours.
    """

    permission_classes = [IsAuthenticatedOrReadOnlyForMovies]

    def list(self, request):
        # Check cache
        cache_threshold = timezone.now() - timedelta(hours=24)
        recommend = Recommendation.objects.filter(cached_at__gte=cache_threshold)
        if not recommend.exists():
            # Fetch from TMDb
            tmdb_data = TMDbAPI.get_trending_movies()
            Recommendation.objects.all().delete()
            for movie in tmdb_data:
                Recommendation.objects.create(
                    tmdb_id=movie['id'],
                    title=movie['title'],
                    popularity=movie.get('popularity', 0.0)
                )
            recommend = Recommendation.objects.all()
        serializer = RecommendationSerializer(recommend, many=True)
        return Response(serializer.data)
