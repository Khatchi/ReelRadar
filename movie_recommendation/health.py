import logging

from django.core.cache import cache
from django.db import DatabaseError, connection
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

logger = logging.getLogger(__name__)


class HealthResponseSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=["ok", "error"])
    database = serializers.ChoiceField(choices=["ok", "unavailable"])
    cache = serializers.ChoiceField(choices=["ok", "unavailable"])


class HealthCheckView(APIView):
    """Public, unthrottled health check verifying database and cache connectivity."""

    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_classes = []

    @extend_schema(
        tags=["Health"],
        summary="Check API, database, and cache health",
        auth=[],
        responses={
            200: OpenApiResponse(response=HealthResponseSerializer, description="Service healthy."),
            503: OpenApiResponse(
                response=HealthResponseSerializer,
                description="Database or cache unavailable.",
            ),
        },
    )
    def get(self, request) -> Response:
        db_status = "ok"
        cache_status = "ok"

        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
        except DatabaseError:
            logger.error("Health check failed: database unreachable")
            db_status = "unavailable"

        try:
            cache.set("health:ping", "1", 5)
            if cache.get("health:ping") != "1":
                cache_status = "unavailable"
        except Exception:
            logger.error("Health check failed: cache unreachable")
            cache_status = "unavailable"

        if db_status != "ok" or cache_status != "ok":
            return Response(
                {"status": "error", "database": db_status, "cache": cache_status},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        return Response(
            {"status": "ok", "database": db_status, "cache": cache_status},
            status=status.HTTP_200_OK,
        )
