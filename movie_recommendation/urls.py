"""
URL configuration for movie_recommendation project.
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
    path('api/v1/', include((v1_urlpatterns, 'v1'))),

    # Swagger and ReDoc documentation
    path('swagger/', schema_view.with_ui('swagger', cache_timeout=0), name='schema-swagger-ui'),
    path('api/docs/', schema_view.with_ui('redoc', cache_timeout=0), name='schema-redoc'),

    # Browsable API session login
    path('api-auth/', include('rest_framework.urls')),
]
