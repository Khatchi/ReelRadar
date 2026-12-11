import unittest
from datetime import timedelta
from unittest.mock import patch

import requests
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APIClient

from movie_recommendation.testing import (
    BaseAPITestCase,
    build_tmdb_movie_detail,
    build_tmdb_movie_list_item,
    create_movie,
    create_user,
)
from movies.models import Movie
from movies.tmdb import TMDbAPI


class MovieViewSetTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create_user(email="viewer@example.com", username="viewer")

    def test_network_guard_blocks_unmocked_requests(self) -> None:
        with self.assertRaises(AssertionError):
            TMDbAPI.get_movie_details(550)

    def test_anonymous_blocked_on_movies_endpoints_currently(self) -> None:
        for name, kwargs in [
            ("movie-list", {}),
            ("movie-trending", {}),
            ("movie-discover", {}),
            ("movie-detail", {"tmdb_id": 550}),
        ]:
            response = self.client.get(reverse(name, kwargs=kwargs))
            self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_list_movies_authenticated_returns_cached_movies(self) -> None:
        create_movie(tmdb_id=550, title="Fight Club", release_year=1999)
        create_movie(tmdb_id=603, title="The Matrix", release_year=1999)
        self.authenticate(self.user)

        response = self.client.get(reverse("movie-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 2)

    @patch("movies.views.TMDbAPI.get_movie_details")
    def test_retrieve_movie_cache_hit_under_24h_skips_tmdb(self, mock_details) -> None:
        create_movie(tmdb_id=550, title="Fight Club", release_year=1999)
        self.authenticate(self.user)

        response = self.client.get(reverse("movie-detail", kwargs={"tmdb_id": 550}))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_details.assert_not_called()
        self.assertEqual(response.data["title"], "Fight Club")

    @patch("movies.views.TMDbAPI.get_movie_details")
    def test_retrieve_movie_cache_miss_fetches_from_tmdb_and_caches(
        self, mock_details
    ) -> None:
        mock_details.return_value = build_tmdb_movie_detail(
            tmdb_id=603, title="The Matrix", release_date="1999-03-31"
        )
        self.authenticate(self.user)

        response = self.client.get(reverse("movie-detail", kwargs={"tmdb_id": 603}))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_details.assert_called_once_with(603)
        self.assertEqual(response.data["title"], "The Matrix")
        self.assertTrue(Movie.objects.filter(tmdb_id=603).exists())

    @patch("movies.views.TMDbAPI.get_movie_details")
    def test_retrieve_movie_expired_cache_over_24h_refetches_from_tmdb(
        self, mock_details
    ) -> None:
        movie = create_movie(tmdb_id=550, title="Old Title", release_year=1999)
        Movie.objects.filter(pk=movie.pk).update(
            cached_at=timezone.now() - timedelta(hours=25)
        )
        mock_details.return_value = build_tmdb_movie_detail(
            tmdb_id=550, title="Updated Title", release_date="1999-10-15"
        )
        self.authenticate(self.user)

        response = self.client.get(reverse("movie-detail", kwargs={"tmdb_id": 550}))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_details.assert_called_once_with(550)
        self.assertEqual(response.data["title"], "Updated Title")

    @patch("movies.views.TMDbAPI.get_trending_movies")
    def test_trending_movies_fetches_and_caches_movies(self, mock_trending) -> None:
        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=10, title="Trending One"),
        ]
        self.authenticate(self.user)

        response = self.client.get(reverse("movie-trending"), {"time_window": "week"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_trending.assert_called_with("week")
        self.assertEqual(len(response.data), 1)
        self.assertTrue(Movie.objects.filter(tmdb_id=10).exists())

        fallback = self.client.get(
            reverse("movie-trending"), {"time_window": "invalid"}
        )
        self.assertEqual(fallback.status_code, status.HTTP_200_OK)
        mock_trending.assert_called_with("day")

    @patch("movies.views.TMDbAPI.discover_movies")
    def test_discover_movies_with_valid_genres(self, mock_discover) -> None:
        mock_discover.return_value = [
            build_tmdb_movie_list_item(tmdb_id=20, title="Action Hit"),
        ]
        self.authenticate(self.user)

        response = self.client.get(reverse("movie-discover"), {"genres": "28, 12"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_discover.assert_called_once_with([28, 12])
        self.assertEqual(len(response.data), 1)

    def test_discover_movies_with_invalid_genres_returns_400(self) -> None:
        self.authenticate(self.user)
        response = self.client.get(reverse("movie-discover"), {"genres": "abc,28"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    @unittest.expectedFailure
    def test_retrieve_invalid_tmdb_id_returns_404(self) -> None:
        # Finding H1 (fixed in Stage 3): MovieViewSet.get_object() raises
        # status.HTTP_404_NOT_FOUND("...") which crashes with TypeError (HTTP 500).
        client = APIClient(raise_request_exception=False)
        client.force_authenticate(user=self.user)

        response = client.get(reverse("movie-detail", kwargs={"tmdb_id": "not-an-int"}))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @unittest.expectedFailure
    @patch("movies.views.TMDbAPI.get_movie_details")
    def test_retrieve_movie_tmdb_error_returns_non_500(self, mock_details) -> None:
        # Finding H1 (fixed in Stage 3): RequestException in MovieViewSet.get_object()
        # triggers raise status.HTTP_404_NOT_FOUND(...) -> TypeError (HTTP 500).
        mock_details.side_effect = requests.RequestException("TMDb down")
        client = APIClient(raise_request_exception=False)
        client.force_authenticate(user=self.user)

        response = client.get(reverse("movie-detail", kwargs={"tmdb_id": 999999}))

        self.assertIn(
            response.status_code,
            [status.HTTP_404_NOT_FOUND, status.HTTP_503_SERVICE_UNAVAILABLE],
        )

    @unittest.expectedFailure
    @patch("movies.views.TMDbAPI.get_trending_movies")
    def test_trending_handles_null_release_date_and_poster_path(
        self, mock_trending
    ) -> None:
        # Finding H4 (fixed in Stage 3): Movie.release_year and poster_path are NOT NULL,
        # so empty release_date / null poster_path from TMDb causes IntegrityError -> 503.
        mock_trending.return_value = [
            build_tmdb_movie_list_item(
                tmdb_id=777,
                title="Upcoming Film",
                release_date="",
                poster_path=None,
            )
        ]
        self.authenticate(self.user)

        response = self.client.get(reverse("movie-trending"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)

    @unittest.expectedFailure
    @patch("movies.views.TMDbAPI.get_trending_movies")
    def test_anonymous_can_browse_trending_and_discover(self, mock_trending) -> None:
        # Finding H5 (fixed in Stage 5): permissions.IsAuthenticated on MovieViewSet
        # blocks anonymous users with 401 before MovieAccessPermission can allow GET.
        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=10, title="Trending One"),
        ]

        response = self.client.get(reverse("movie-trending"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
