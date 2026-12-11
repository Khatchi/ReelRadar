"""
URL configuration for movie_recommendation project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
"""

from django.contrib import admin
from django.urls import include, path
from drf_yasg import openapi
from drf_yasg.views import get_schema_view
from rest_framework import permissions
from rest_framework.routers import DefaultRouter

from accounts.auth import CustomTokenObtainPairView, CustomTokenRefreshView
from accounts.views import UserViewSet
from movies.views import MovieViewSet, RatingViewSet, WatchlistViewSet
from recommendations.views import RecommendationViewSet

schema_view = get_schema_view(
    openapi.Info(
        title="Movie Recommendation API",
        default_version='v1',
        description="API for movie recommendations with TMDb integration",
    ),
    public=True,
    permission_classes=(permissions.AllowAny,),
)

router = DefaultRouter()
router.register(r'users', UserViewSet, basename='user')
router.register(r'movies', MovieViewSet, basename='movie')
router.register(r'ratings', RatingViewSet, basename='rating')
router.register(r'watchlist', WatchlistViewSet, basename='watchlist')
router.register(r'recommendations', RecommendationViewSet, basename='recommendation')


urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/', include(router.urls)),

    # Swagger documentation
    path('swagger/', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),

    # Documentation endpoints
    path('api/docs/', schema_view.with_ui('redoc', cache_timeout=0), name='schema-redoc'),

    # rest_framework authentication
    path('api-auth/', include('rest_framework.urls')),

    # Account & JWT authentication endpoints
    path('api/auth/', include('accounts.urls')),
    path('api/token/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('api/token/refresh/', CustomTokenRefreshView.as_view(), name='token_refresh'),
]
