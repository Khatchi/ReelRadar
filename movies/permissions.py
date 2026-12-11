from rest_framework.permissions import SAFE_METHODS, BasePermission


class IsAuthenticatedOrReadOnlyForMovies(BasePermission):
    """Allow anonymous read-only access; require authentication for writes."""

    def has_permission(self, request, view) -> bool:
        if request.method in SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_authenticated)


class MovieAccessPermission(BasePermission):
    """Allow anonymous and authenticated users read-only access to movie endpoints."""

    def has_permission(self, request, view) -> bool:
        return request.method in SAFE_METHODS


class IsOwnerOrAdmin(BasePermission):
    """Allow authenticated users to access only their own objects; staff may access all."""

    def has_permission(self, request, view) -> bool:
        return bool(request.user and request.user.is_authenticated)

    def has_object_permission(self, request, view, obj) -> bool:
        return bool(request.user.is_staff or obj.user_id == request.user.user_id)
