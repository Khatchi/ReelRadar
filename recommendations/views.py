from datetime import timedelta

from django.utils import timezone
from rest_framework import viewsets
from rest_framework.response import Response

from movies.permissions import IsAuthenticatedOrReadOnlyForMovies
from movies.tmdb import TMDbAPI
from recommendations.models import Recommendation
from recommendations.serializers import RecommendationSerializer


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
                    popularity=movie.get('popularity', 0.0),
                )
            recommend = Recommendation.objects.all()
        serializer = RecommendationSerializer(recommend, many=True)
        return Response(serializer.data)
