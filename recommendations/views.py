from rest_framework import viewsets
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from movies.permissions import IsAuthenticatedOrReadOnlyForMovies
from recommendations.schema import recommendation_viewset_schema
from recommendations.serializers import RecommendationResponseSerializer
from recommendations.services import DEFAULT_LIMIT, MAX_LIMIT, get_recommendations_for_user


@recommendation_viewset_schema
class RecommendationViewSet(viewsets.ViewSet):
    """Thin ViewSet delegating movie recommendations to recommendations.services."""

    permission_classes = [IsAuthenticatedOrReadOnlyForMovies]

    def list(self, request) -> Response:
        raw_limit = request.query_params.get('limit')
        if raw_limit is None:
            limit = DEFAULT_LIMIT
        else:
            try:
                limit = int(raw_limit)
            except ValueError:
                raise ValidationError({'limit': 'Limit must be an integer.'}) from None
            if limit < 1 or limit > MAX_LIMIT:
                raise ValidationError({'limit': f'Limit must be between 1 and {MAX_LIMIT}.'})

        payload = get_recommendations_for_user(request.user, limit=limit)
        serializer = RecommendationResponseSerializer(payload)
        return Response(serializer.data)
