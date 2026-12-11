from django.conf import settings
from drf_spectacular.utils import OpenApiResponse
from rest_framework import serializers
from rest_framework.permissions import BasePermission


class DocsAccessPermission(BasePermission):
    """Allow public access to API docs when DEBUG is True; require staff when False."""

    def has_permission(self, request, view) -> bool:
        if settings.DEBUG:
            return True
        return bool(request.user and request.user.is_authenticated and request.user.is_staff)


class ErrorDetailSerializer(serializers.Serializer):
    code = serializers.CharField()
    message = serializers.CharField()
    details = serializers.JSONField(allow_null=True)


class ErrorEnvelopeSerializer(serializers.Serializer):
    error = ErrorDetailSerializer()


ERROR_400 = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="Validation error (field errors in error.details).",
)
ERROR_401 = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="Authentication credentials were missing or invalid.",
)
ERROR_403 = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="You do not have permission to perform this action.",
)
ERROR_404 = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="Requested resource was not found.",
)
ERROR_429 = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="Rate limit exceeded.",
)
ERROR_503 = OpenApiResponse(
    response=ErrorEnvelopeSerializer,
    description="Upstream service is temporarily unavailable.",
)
