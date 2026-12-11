"""
URL configuration for movie_recommendation project.
"""

from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from rest_framework.routers import DefaultRouter

from accounts.auth import CustomTokenObtainPairView, CustomTokenRefreshView
from accounts.views import UserViewSet
from movie_recommendation.health import HealthCheckView
from movie_recommendation.schema import DocsAccessPermission
from movies.views import MovieViewSet, RatingViewSet, WatchlistViewSet
from recommendations.views import RecommendationViewSet

v1_router = DefaultRouter()
v1_router.register(r'users', UserViewSet, basename='user')
v1_router.register(r'movies', MovieViewSet, basename='movie')
v1_router.register(r'ratings', RatingViewSet, basename='rating')
v1_router.register(r'watchlist', WatchlistViewSet, basename='watchlist')
v1_router.register(r'recommendations', RecommendationViewSet, basename='recommendation')

v1_urlpatterns = [
    path('', include(v1_router.urls)),
    path('auth/', include('accounts.urls')),
    path('token/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', CustomTokenRefreshView.as_view(), name='token_refresh'),
]

urlpatterns = [
    path('admin/', admin.site.urls),
    path('health/', HealthCheckView.as_view(), name='health-check'),
    path('api/v1/', include((v1_urlpatterns, 'v1'))),

    # OpenAPI 3 schema and interactive docs (public when DEBUG=True, staff-only when DEBUG=False)
    path(
        'api/schema/',
        SpectacularAPIView.as_view(permission_classes=[DocsAccessPermission]),
        name='schema',
    ),
    path(
        'swagger/',
        SpectacularSwaggerView.as_view(
            url_name='schema',
            permission_classes=[DocsAccessPermission],
        ),
        name='schema-swagger-ui',
    ),
    path(
        'redoc/',
        SpectacularRedocView.as_view(
            url_name='schema',
            permission_classes=[DocsAccessPermission],
        ),
        name='schema-redoc',
    ),

    # Browsable API session login
    path('api-auth/', include('rest_framework.urls')),
]
