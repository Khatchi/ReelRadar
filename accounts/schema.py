from drf_spectacular.utils import OpenApiResponse, extend_schema, extend_schema_view
from rest_framework import serializers

from accounts.serializers import (
    CurrentUserSerializer,
    LogoutSerializer,
    PasswordChangeSerializer,
    RegisterSerializer,
    UserSerializer,
)
from movie_recommendation.schema import ERROR_400, ERROR_401, ERROR_403, ERROR_404, ERROR_429


class TokenPairResponseSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    user_id = serializers.UUIDField()


class TokenRefreshResponseSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()


class MessageResponseSerializer(serializers.Serializer):
    detail = serializers.CharField()


token_obtain_schema = extend_schema_view(
    post=extend_schema(
        tags=["Auth"],
        summary="Obtain JWT access and refresh tokens",
        auth=[],
        responses={
            200: TokenPairResponseSerializer,
            400: ERROR_400,
            401: ERROR_401,
            429: ERROR_429,
        },
    )
)

token_refresh_schema = extend_schema_view(
    post=extend_schema(
        tags=["Auth"],
        summary="Refresh an access token and rotate refresh token",
        auth=[],
        responses={
            200: TokenRefreshResponseSerializer,
            400: ERROR_400,
            401: ERROR_401,
            429: ERROR_429,
        },
    )
)

register_schema = extend_schema_view(
    post=extend_schema(
        tags=["Auth"],
        summary="Register a new user account",
        auth=[],
        request=RegisterSerializer,
        responses={201: RegisterSerializer, 400: ERROR_400, 429: ERROR_429},
    )
)

logout_schema = extend_schema_view(
    post=extend_schema(
        tags=["Auth"],
        summary="Blacklist a refresh token to log out",
        request=LogoutSerializer,
        responses={
            205: OpenApiResponse(description="Refresh token blacklisted."),
            400: ERROR_400,
            401: ERROR_401,
        },
    )
)

current_user_schema = extend_schema_view(
    get=extend_schema(
        tags=["Auth"],
        summary="Retrieve the authenticated user profile",
        responses={200: CurrentUserSerializer, 401: ERROR_401},
    ),
    patch=extend_schema(
        tags=["Auth"],
        summary="Update the authenticated user profile",
        request=CurrentUserSerializer,
        responses={200: CurrentUserSerializer, 400: ERROR_400, 401: ERROR_401},
    ),
)

password_change_schema = extend_schema_view(
    post=extend_schema(
        tags=["Auth"],
        summary="Change password and revoke existing refresh tokens",
        request=PasswordChangeSerializer,
        responses={200: MessageResponseSerializer, 400: ERROR_400, 401: ERROR_401},
    )
)

user_viewset_schema = extend_schema_view(
    list=extend_schema(
        tags=["Users"],
        summary="List user accounts",
        responses={200: UserSerializer(many=True), 401: ERROR_401},
    ),
    create=extend_schema(
        tags=["Users"],
        summary="Create a user account (staff only)",
        responses={201: UserSerializer, 400: ERROR_400, 401: ERROR_401, 403: ERROR_403},
    ),
    retrieve=extend_schema(
        tags=["Users"],
        summary="Retrieve a user account",
        responses={200: UserSerializer, 401: ERROR_401, 404: ERROR_404},
    ),
    update=extend_schema(
        tags=["Users"],
        summary="Replace a user account",
        responses={
            200: UserSerializer,
            400: ERROR_400,
            401: ERROR_401,
            403: ERROR_403,
            404: ERROR_404,
        },
    ),
    partial_update=extend_schema(
        tags=["Users"],
        summary="Partially update a user account",
        responses={
            200: UserSerializer,
            400: ERROR_400,
            401: ERROR_401,
            403: ERROR_403,
            404: ERROR_404,
        },
    ),
    destroy=extend_schema(
        tags=["Users"],
        summary="Delete a user account (staff only)",
        responses={
            204: OpenApiResponse(description="User deleted."),
            401: ERROR_401,
            403: ERROR_403,
            404: ERROR_404,
        },
    ),
)
