import logging
from datetime import timedelta

import requests
from django.db import transaction
from django.utils import timezone
from rest_framework import status, viewsets
from rest_framework.response import Response

from movies.permissions import IsAuthenticatedOrReadOnlyForMovies
from movies.tmdb import TMDbAPI, TMDbError
from recommendations.models import Recommendation
from recommendations.serializers import RecommendationSerializer

logger = logging.getLogger(__name__)


class RecommendationViewSet(viewsets.ViewSet):
    """ViewSet for retrieving movie recommendations.
    - Fetches trending movies from TMDb and caches them in the database for 24 hours.
    """

    permission_classes = [IsAuthenticatedOrReadOnlyForMovies]

    def list(self, request):
        cache_threshold = timezone.now() - timedelta(hours=24)
        recommend = Recommendation.objects.filter(cached_at__gte=cache_threshold)
        if not recommend.exists():
            try:
                tmdb_data = TMDbAPI.get_trending_movies()
            except (TMDbError, requests.RequestException) as exc:
                logger.error("Error fetching recommendations from TMDb: %s", exc)
                return Response(
                    {'error': 'Recommendation service is temporarily unavailable.'},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

            with transaction.atomic():
                Recommendation.objects.all().delete()
                Recommendation.objects.bulk_create(
                    [
                        Recommendation(
                            tmdb_id=movie['id'],
                            title=movie.get('title') or '',
                            popularity=movie.get('popularity') or 0.0,
                        )
                        for movie in tmdb_data
                    ]
                )
            recommend = Recommendation.objects.all()
        serializer = RecommendationSerializer(recommend, many=True)
        return Response(serializer.data)
