from django.urls import include, path
from rest_framework.routers import DefaultRouter

from movies.views import MovieViewSet, RatingViewSet, WatchlistViewSet

router = DefaultRouter()

router.register(r'movies', MovieViewSet, basename='movie')
router.register(r'ratings', RatingViewSet, basename='rating')
router.register(r'watchlist', WatchlistViewSet, basename='watchlist')

urlpatterns = [
    path('', include(router.urls)),
]
