from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, extend_schema_view

from movie_recommendation.schema import ERROR_400, ERROR_429, ERROR_503
from recommendations.serializers import RecommendationResponseSerializer

recommendation_viewset_schema = extend_schema_view(
    list=extend_schema(
        tags=["Recommendations"],
        summary="Get personalized or trending movie recommendations",
        auth=[{}, {"jwtAuth": []}],
        parameters=[
            OpenApiParameter(
                name="limit",
                type=OpenApiTypes.INT,
                required=False,
                description="Number of recommendations to return (1 to 20, default 10).",
            ),
        ],
        responses={
            200: RecommendationResponseSerializer,
            400: ERROR_400,
            429: ERROR_429,
            503: ERROR_503,
        },
    )
)
