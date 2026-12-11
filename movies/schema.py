from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import (
    OpenApiParameter,
    OpenApiResponse,
    extend_schema,
    extend_schema_view,
)

from movie_recommendation.schema import ERROR_400, ERROR_401, ERROR_404, ERROR_429, ERROR_503
from movies.serializers import MovieSerializer, RatingSerializer, WatchlistSerializer

movie_viewset_schema = extend_schema_view(
    list=extend_schema(
        tags=["Movies"],
        summary="List cached movies with filtering and search",
        auth=[],
        responses={200: MovieSerializer(many=True), 429: ERROR_429},
    ),
    retrieve=extend_schema(
        tags=["Movies"],
        summary="Retrieve movie details from cache or TMDb",
        auth=[],
        responses={200: MovieSerializer, 404: ERROR_404, 429: ERROR_429, 503: ERROR_503},
    ),
    trending=extend_schema(
        tags=["Movies"],
        summary="List trending movies from TMDb",
        auth=[],
        parameters=[
            OpenApiParameter(
                name="time_window",
                type=OpenApiTypes.STR,
                enum=["day", "week"],
                required=False,
                description="Trending window: 'day' (default) or 'week'.",
            ),
        ],
        responses={200: MovieSerializer(many=True), 429: ERROR_429, 503: ERROR_503},
    ),
    discover=extend_schema(
        tags=["Movies"],
        summary="Discover movies from TMDb by genre",
        auth=[],
        parameters=[
            OpenApiParameter(
                name="genres",
                type=OpenApiTypes.STR,
                required=False,
                description="Comma-separated TMDb genre IDs (e.g. '28,12').",
            ),
        ],
        responses={
            200: MovieSerializer(many=True),
            400: ERROR_400,
            429: ERROR_429,
            503: ERROR_503,
        },
    ),
)

rating_viewset_schema = extend_schema_view(
    list=extend_schema(
        tags=["Ratings"],
        summary="List movie ratings for the current user",
        responses={200: RatingSerializer(many=True), 401: ERROR_401},
    ),
    create=extend_schema(
        tags=["Ratings"],
        summary="Create a movie rating",
        responses={
            201: RatingSerializer,
            400: ERROR_400,
            401: ERROR_401,
            404: ERROR_404,
            503: ERROR_503,
        },
    ),
    retrieve=extend_schema(
        tags=["Ratings"],
        summary="Retrieve a movie rating",
        responses={200: RatingSerializer, 401: ERROR_401, 404: ERROR_404},
    ),
    update=extend_schema(
        tags=["Ratings"],
        summary="Replace a movie rating",
        responses={200: RatingSerializer, 400: ERROR_400, 401: ERROR_401, 404: ERROR_404},
    ),
    partial_update=extend_schema(
        tags=["Ratings"],
        summary="Update a movie rating score",
        responses={200: RatingSerializer, 400: ERROR_400, 401: ERROR_401, 404: ERROR_404},
    ),
    destroy=extend_schema(
        tags=["Ratings"],
        summary="Delete a movie rating",
        responses={
            204: OpenApiResponse(description="Rating deleted."),
            401: ERROR_401,
            404: ERROR_404,
        },
    ),
)

watchlist_viewset_schema = extend_schema_view(
    list=extend_schema(
        tags=["Watchlist"],
        summary="List watchlist entries for the current user",
        responses={200: WatchlistSerializer(many=True), 401: ERROR_401},
    ),
    create=extend_schema(
        tags=["Watchlist"],
        summary="Add a movie to the watchlist",
        responses={
            201: WatchlistSerializer,
            400: ERROR_400,
            401: ERROR_401,
            404: ERROR_404,
            503: ERROR_503,
        },
    ),
    retrieve=extend_schema(
        tags=["Watchlist"],
        summary="Retrieve a watchlist entry",
        responses={200: WatchlistSerializer, 401: ERROR_401, 404: ERROR_404},
    ),
    update=extend_schema(
        tags=["Watchlist"],
        summary="Replace a watchlist entry",
        responses={200: WatchlistSerializer, 400: ERROR_400, 401: ERROR_401, 404: ERROR_404},
    ),
    partial_update=extend_schema(
        tags=["Watchlist"],
        summary="Partially update a watchlist entry",
        responses={200: WatchlistSerializer, 400: ERROR_400, 401: ERROR_401, 404: ERROR_404},
    ),
    destroy=extend_schema(
        tags=["Watchlist"],
        summary="Remove a movie from the watchlist",
        responses={
            204: OpenApiResponse(description="Watchlist entry deleted."),
            401: ERROR_401,
            404: ERROR_404,
        },
    ),
)
