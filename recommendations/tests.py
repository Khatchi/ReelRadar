from datetime import timedelta
from unittest.mock import patch

import requests
from django.urls import reverse
from django.utils import timezone
from rest_framework import status

from movie_recommendation.testing import (
    BaseAPITestCase,
    build_tmdb_movie_list_item,
    create_recommendation,
    create_user,
)
from movies.tmdb import TMDbError
from recommendations.models import Recommendation


class RecommendationViewSetTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create_user(email="rec@example.com", username="recuser")

    @patch("recommendations.views.TMDbAPI.get_trending_movies")
    def test_anonymous_can_list_recommendations_cache_miss_calls_tmdb(
        self, mock_trending
    ) -> None:
        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=101, title="Movie A", popularity=90.0),
            build_tmdb_movie_list_item(tmdb_id=102, title="Movie B", popularity=75.0),
        ]

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_trending.assert_called_once()
        self.assertEqual(len(response.data), 2)
        self.assertEqual(Recommendation.objects.count(), 2)

    @patch("recommendations.views.TMDbAPI.get_trending_movies")
    def test_authenticated_recommendations_cache_hit_skips_tmdb(
        self, mock_trending
    ) -> None:
        create_recommendation(tmdb_id=201, title="Cached Rec", popularity=88.0)
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_trending.assert_not_called()
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["tmdb_id"], 201)

    @patch("recommendations.views.TMDbAPI.get_trending_movies")
    def test_expired_recommendations_cache_refetches_from_tmdb(
        self, mock_trending
    ) -> None:
        old = create_recommendation(tmdb_id=301, title="Old Rec", popularity=50.0)
        Recommendation.objects.filter(pk=old.pk).update(
            cached_at=timezone.now() - timedelta(hours=25)
        )
        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=302, title="Fresh Rec", popularity=95.0),
        ]

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_trending.assert_called_once()
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["tmdb_id"], 302)

    def test_anonymous_cannot_post_to_recommendations(self) -> None:
        response = self.client.post(reverse("v1:recommendation-list"), {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    @patch("recommendations.views.TMDbAPI.get_trending_movies")
    def test_recommendations_tmdb_failure_returns_503_not_500(
        self, mock_trending
    ) -> None:
        mock_trending.side_effect = requests.RequestException("TMDb unavailable")

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    @patch("recommendations.views.TMDbAPI.get_trending_movies")
    def test_recommendations_tmdb_error_returns_503_without_internal_details(
        self, mock_trending
    ) -> None:
        mock_trending.side_effect = TMDbError("sensitive upstream detail")

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertNotIn("sensitive upstream detail", str(response.data))
