import io
import json
from datetime import timedelta
from unittest.mock import MagicMock, patch

import requests
import urllib3
from django.test import SimpleTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound

from movie_recommendation.testing import (
    BaseAPITestCase,
    build_tmdb_movie_detail,
    build_tmdb_movie_list_item,
    create_movie,
    create_user,
)
from movies.models import Movie
from movies.services import ServiceUnavailable, get_or_fetch_movie
from movies.tmdb import (
    TMDbAPI,
    TMDbError,
    TMDbNotFoundError,
    build_tmdb_session,
    normalize_discover_cache_key,
)


class TMDbAPITests(BaseAPITestCase):
    def test_normalize_discover_cache_key_sorts_and_deduplicates(self) -> None:
        self.assertEqual(normalize_discover_cache_key(None), "tmdb:discover:all")
        self.assertEqual(normalize_discover_cache_key([]), "tmdb:discover:all")
        self.assertEqual(
            normalize_discover_cache_key([28, 12, 28]),
            normalize_discover_cache_key([12, 28]),
        )
        self.assertEqual(normalize_discover_cache_key([28, 12]), "tmdb:discover:12_28")

    @patch("requests.Session.get")
    def test_discover_movies_shares_cache_for_reordered_genres(self, mock_get) -> None:
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {"results": [build_tmdb_movie_list_item(tmdb_id=1)]}
        mock_get.return_value = mock_resp

        first = TMDbAPI.discover_movies([28, 12])
        second = TMDbAPI.discover_movies([12, 28, 28])

        self.assertEqual(first, second)
        mock_get.assert_called_once()

    @patch("requests.Session.get")
    def test_get_movie_genres_fetches_and_caches_map(self, mock_get) -> None:
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = {
            "genres": [{"id": 28, "name": "Action"}, {"id": 18, "name": "Drama"}]
        }
        mock_get.return_value = mock_resp

        first = TMDbAPI.get_movie_genres()
        second = TMDbAPI.get_movie_genres()

        self.assertEqual(first, {28: "Action", 18: "Drama"})
        self.assertEqual(second, first)
        mock_get.assert_called_once()

    @patch("requests.Session.get")
    def test_get_movie_details_passes_timeout(self, mock_get) -> None:
        mock_resp = MagicMock(status_code=200)
        mock_resp.json.return_value = build_tmdb_movie_detail(tmdb_id=550)
        mock_get.return_value = mock_resp

        data = TMDbAPI.get_movie_details(550)

        self.assertEqual(data["id"], 550)
        _, kwargs = mock_get.call_args
        self.assertEqual(kwargs["timeout"], TMDbAPI.REQUEST_TIMEOUT)

    @patch("requests.Session.get")
    def test_get_movie_details_maps_404_to_tmdb_not_found_error(self, mock_get) -> None:
        mock_get.return_value = MagicMock(status_code=404)

        with self.assertRaises(TMDbNotFoundError):
            TMDbAPI.get_movie_details(9999999)

    @patch("requests.Session.get")
    def test_get_movie_details_maps_timeout_to_tmdb_error(self, mock_get) -> None:
        mock_get.side_effect = requests.Timeout("connect timed out")

        with self.assertRaises(TMDbError):
            TMDbAPI.get_movie_details(550)

    @patch("requests.Session.get")
    def test_get_trending_movies_maps_5xx_to_tmdb_error(self, mock_get) -> None:
        mock_resp = MagicMock(status_code=500)
        mock_resp.raise_for_status.side_effect = requests.HTTPError("500 Server Error")
        mock_get.return_value = mock_resp

        with self.assertRaises(TMDbError):
            TMDbAPI.get_trending_movies()


class MovieServiceTests(BaseAPITestCase):
    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_get_or_fetch_movie_returns_cached_without_calling_tmdb(
        self, mock_details
    ) -> None:
        existing = create_movie(tmdb_id=550, title="Fight Club")

        movie = get_or_fetch_movie(550)

        self.assertEqual(movie.pk, existing.pk)
        mock_details.assert_not_called()

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_get_or_fetch_movie_404_raises_not_found(self, mock_details) -> None:
        mock_details.side_effect = TMDbNotFoundError("missing")

        with self.assertRaises(NotFound):
            get_or_fetch_movie(999999)

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_get_or_fetch_movie_tmdb_error_raises_service_unavailable(
        self, mock_details
    ) -> None:
        mock_details.side_effect = TMDbError("upstream timeout")

        with self.assertRaises(ServiceUnavailable):
            get_or_fetch_movie(550)

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_get_or_fetch_movie_unexpected_payload_raises_service_unavailable(
        self, mock_details
    ) -> None:
        mock_details.return_value = {"unexpected": "shape"}

        with self.assertRaises(ServiceUnavailable):
            get_or_fetch_movie(550)


class MovieViewSetTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create_user(email="viewer@example.com", username="viewer")

    def test_network_guard_blocks_unmocked_requests(self) -> None:
        with self.assertRaises(AssertionError):
            TMDbAPI.get_movie_details(550)

    @patch("movies.views.get_genre_map", return_value={28: "Action"})
    @patch("movies.services.TMDbAPI.get_movie_details")
    @patch("movies.views.TMDbAPI.discover_movies")
    @patch("movies.views.TMDbAPI.get_trending_movies")
    def test_anonymous_can_read_all_movie_endpoints(
        self, mock_trending, mock_discover, mock_details, _mock_genres
    ) -> None:
        create_movie(tmdb_id=550, title="Fight Club", release_year=1999)
        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=10, title="Trending One", genre_ids=[28]),
        ]
        mock_discover.return_value = [
            build_tmdb_movie_list_item(tmdb_id=20, title="Discover One", genre_ids=[28]),
        ]

        self.assertEqual(
            self.client.get(reverse("v1:movie-list")).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.get(reverse("v1:movie-detail", kwargs={"tmdb_id": 550})).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.get(reverse("v1:movie-trending")).status_code,
            status.HTTP_200_OK,
        )
        self.assertEqual(
            self.client.get(reverse("v1:movie-discover")).status_code,
            status.HTTP_200_OK,
        )
        mock_details.assert_not_called()

    def test_delete_movie_is_not_allowed(self) -> None:
        create_movie(tmdb_id=550, title="Fight Club", release_year=1999)
        self.authenticate(self.user)

        response = self.client.delete(reverse("v1:movie-detail", kwargs={"tmdb_id": 550}))

        self.assertIn(
            response.status_code,
            [status.HTTP_403_FORBIDDEN, status.HTTP_405_METHOD_NOT_ALLOWED],
        )

    def test_list_movies_authenticated_returns_paginated_cached_movies(self) -> None:
        create_movie(tmdb_id=550, title="Fight Club", release_year=1999)
        create_movie(tmdb_id=603, title="The Matrix", release_year=1999)
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:movie-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(set(response.data.keys()), {"count", "next", "previous", "results"})
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(len(response.data["results"]), 2)

    def test_movie_list_pagination_page_size_and_max_cap(self) -> None:
        for i in range(1, 26):
            create_movie(tmdb_id=1000 + i, title=f"Movie {i}", release_year=2000 + (i % 20))

        default_resp = self.client.get(reverse("v1:movie-list"))
        self.assertEqual(default_resp.data["count"], 25)
        self.assertEqual(len(default_resp.data["results"]), 20)
        self.assertIsNotNone(default_resp.data["next"])

        custom_resp = self.client.get(reverse("v1:movie-list"), {"page_size": 5, "page": 2})
        self.assertEqual(len(custom_resp.data["results"]), 5)
        self.assertIsNotNone(custom_resp.data["previous"])

        capped_resp = self.client.get(reverse("v1:movie-list"), {"page_size": 500})
        self.assertEqual(len(capped_resp.data["results"]), 25)

    def test_movie_filtering_search_and_ordering(self) -> None:
        create_movie(
            tmdb_id=1,
            title="Inception",
            release_year=2010,
            genres=["Sci-Fi", "Action"],
            average_rating=9.0,
            popularity=95.0,
        )
        create_movie(
            tmdb_id=2,
            title="The Notebook",
            release_year=2004,
            genres=["Romance", "Drama"],
            average_rating=7.0,
            popularity=60.0,
        )
        create_movie(
            tmdb_id=3,
            title="Interstellar",
            release_year=2014,
            genres=["Sci-Fi", "Drama"],
            average_rating=8.5,
            popularity=99.0,
        )

        by_genre = self.client.get(reverse("v1:movie-list"), {"genre": "Sci-Fi"})
        self.assertEqual({m["tmdb_id"] for m in by_genre.data["results"]}, {1, 3})

        by_year = self.client.get(
            reverse("v1:movie-list"),
            {"release_year_min": 2005, "release_year_max": 2012},
        )
        self.assertEqual([m["tmdb_id"] for m in by_year.data["results"]], [1])

        by_rating = self.client.get(reverse("v1:movie-list"), {"min_rating": 8.0})
        self.assertEqual({m["tmdb_id"] for m in by_rating.data["results"]}, {1, 3})

        by_search = self.client.get(reverse("v1:movie-list"), {"search": "Incep"})
        self.assertEqual([m["tmdb_id"] for m in by_search.data["results"]], [1])

        by_pop = self.client.get(reverse("v1:movie-list"), {"ordering": "-popularity"})
        self.assertEqual([m["tmdb_id"] for m in by_pop.data["results"]], [3, 1, 2])

        by_avg = self.client.get(reverse("v1:movie-list"), {"ordering": "average_rating"})
        self.assertEqual([m["tmdb_id"] for m in by_avg.data["results"]], [2, 3, 1])

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_retrieve_movie_cache_hit_under_24h_skips_tmdb(self, mock_details) -> None:
        create_movie(tmdb_id=550, title="Fight Club", release_year=1999)
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:movie-detail", kwargs={"tmdb_id": 550}))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_details.assert_not_called()
        self.assertEqual(response.data["title"], "Fight Club")

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_retrieve_movie_cache_miss_fetches_from_tmdb_and_caches(
        self, mock_details
    ) -> None:
        mock_details.return_value = build_tmdb_movie_detail(
            tmdb_id=603, title="The Matrix", release_date="1999-03-31"
        )
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:movie-detail", kwargs={"tmdb_id": 603}))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_details.assert_called_once_with(603)
        self.assertEqual(response.data["title"], "The Matrix")
        self.assertTrue(Movie.objects.filter(tmdb_id=603).exists())

    @patch("movies.services.TMDbAPI.get_movie_details")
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

        response = self.client.get(reverse("v1:movie-detail", kwargs={"tmdb_id": 550}))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_details.assert_called_once_with(550)
        self.assertEqual(response.data["title"], "Updated Title")

    @patch("movies.views.get_genre_map", return_value={28: "Action", 12: "Adventure"})
    @patch("movies.views.TMDbAPI.get_trending_movies")
    def test_trending_movies_fetches_caches_and_maps_genre_ids(
        self, mock_trending, _mock_genres
    ) -> None:
        mock_trending.return_value = [
            build_tmdb_movie_list_item(
                tmdb_id=10, title="Trending One", genre_ids=[28, 12]
            ),
        ]
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:movie-trending"), {"time_window": "week"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_trending.assert_called_with("week")
        self.assertEqual(len(response.data), 1)
        cached = Movie.objects.get(tmdb_id=10)
        self.assertEqual(cached.genres, ["Action", "Adventure"])

        fallback = self.client.get(
            reverse("v1:movie-trending"), {"time_window": "invalid"}
        )
        self.assertEqual(fallback.status_code, status.HTTP_200_OK)
        mock_trending.assert_called_with("day")

    @patch("movies.views.get_genre_map", return_value={28: "Action"})
    @patch("movies.views.TMDbAPI.discover_movies")
    def test_discover_movies_with_valid_genres(self, mock_discover, _mock_genres) -> None:
        mock_discover.return_value = [
            build_tmdb_movie_list_item(tmdb_id=20, title="Action Hit", genre_ids=[28]),
        ]
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:movie-discover"), {"genres": "28, 12"})

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        mock_discover.assert_called_once_with([28, 12])
        self.assertEqual(len(response.data), 1)

    def test_discover_movies_with_invalid_genres_returns_400(self) -> None:
        self.authenticate(self.user)
        response = self.client.get(reverse("v1:movie-discover"), {"genres": "abc,28"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_retrieve_invalid_tmdb_id_returns_404(self) -> None:
        self.authenticate(self.user)

        response = self.client.get(
            reverse("v1:movie-detail", kwargs={"tmdb_id": "not-an-int"})
        )

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_retrieve_nonexistent_tmdb_movie_returns_404(self, mock_details) -> None:
        mock_details.side_effect = TMDbNotFoundError("not found")
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:movie-detail", kwargs={"tmdb_id": 9999999}))

        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_retrieve_movie_tmdb_error_returns_non_500(self, mock_details) -> None:
        mock_details.side_effect = requests.RequestException("secret internal traceback")
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:movie-detail", kwargs={"tmdb_id": 999999}))

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertNotIn("secret internal traceback", str(response.data))

    @patch("movies.views.get_genre_map", return_value={})
    @patch("movies.views.TMDbAPI.get_trending_movies")
    def test_trending_handles_null_release_date_and_poster_path(
        self, mock_trending, _mock_genres
    ) -> None:
        mock_trending.return_value = [
            build_tmdb_movie_list_item(
                tmdb_id=777,
                title="Upcoming Film",
                release_date="",
                poster_path=None,
                overview=None,
            )
        ]
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:movie-trending"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        movie = Movie.objects.get(tmdb_id=777)
        self.assertIsNone(movie.release_year)
        self.assertEqual(movie.poster_path, "")
        self.assertEqual(movie.overview, "")

    @patch("movies.views.get_genre_map", return_value={})
    @patch("movies.views.TMDbAPI.get_trending_movies")
    def test_anonymous_can_browse_trending_and_discover(
        self, mock_trending, _mock_genres
    ) -> None:
        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=10, title="Trending One"),
        ]

        response = self.client.get(reverse("v1:movie-trending"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)


def _fake_urllib3_response(status_code: int, body: dict | None = None):
    raw = json.dumps(body or {}).encode("utf-8")
    return urllib3.response.HTTPResponse(
        body=io.BytesIO(raw),
        headers={"Content-Type": "application/json"},
        status=status_code,
        preload_content=False,
    )


@override_settings(TMDB_API_KEY="test-tmdb-key")
class TMDbRetryTests(SimpleTestCase):
    def test_retry_policy_configuration(self) -> None:
        session = build_tmdb_session()
        retry = session.get_adapter("https://api.themoviedb.org").max_retries
        self.assertEqual(retry.total, 2)
        self.assertEqual(retry.backoff_max, 2.0)
        self.assertTrue(retry.respect_retry_after_header)
        self.assertEqual(retry.status_forcelist, (429, 502, 503, 504))
        self.assertNotIn(404, retry.status_forcelist)
        self.assertNotIn(400, retry.status_forcelist)

    @patch("urllib3.connectionpool.HTTPConnectionPool._make_request")
    def test_retries_on_503_then_succeeds(self, mock_make_request) -> None:
        mock_make_request.side_effect = [
            _fake_urllib3_response(503, {"status_message": "overloaded"}),
            _fake_urllib3_response(200, build_tmdb_movie_detail(tmdb_id=550)),
        ]
        session = build_tmdb_session(backoff_factor=0)

        with patch.object(TMDbAPI, "_get_session", return_value=session):
            data = TMDbAPI.get_movie_details(550)

        self.assertEqual(data["id"], 550)
        self.assertEqual(mock_make_request.call_count, 2)

    @patch("urllib3.connectionpool.HTTPConnectionPool._make_request")
    def test_retries_exhausted_on_503_raises_tmdb_error(self, mock_make_request) -> None:
        mock_make_request.side_effect = [
            _fake_urllib3_response(503),
            _fake_urllib3_response(503),
            _fake_urllib3_response(503),
        ]
        session = build_tmdb_session(backoff_factor=0)

        with patch.object(TMDbAPI, "_get_session", return_value=session):
            with self.assertRaises(TMDbError):
                TMDbAPI.get_movie_details(550)

        self.assertEqual(mock_make_request.call_count, 3)

    @patch("urllib3.connectionpool.HTTPConnectionPool._make_request")
    def test_does_not_retry_on_404(self, mock_make_request) -> None:
        mock_make_request.side_effect = [_fake_urllib3_response(404)]
        session = build_tmdb_session(backoff_factor=0)

        with patch.object(TMDbAPI, "_get_session", return_value=session):
            with self.assertRaises(TMDbNotFoundError):
                TMDbAPI.get_movie_details(999999)

        self.assertEqual(mock_make_request.call_count, 1)


    @override_settings(TMDB_API_KEY="SUPER_SECRET_TMDB_KEY_999")
    @patch("requests.Session.get")
    def test_tmdb_error_and_logs_never_expose_api_key(self, mock_get) -> None:
        mock_get.side_effect = requests.ConnectionError(
            "HTTPSConnectionPool: /3/movie/550?api_key=SUPER_SECRET_TMDB_KEY_999"
        )
        with self.assertLogs("movies.tmdb", level="ERROR") as captured:
            with self.assertRaises(TMDbError) as ctx:
                TMDbAPI.get_movie_details(550)

        self.assertNotIn("SUPER_SECRET_TMDB_KEY_999", str(ctx.exception))
        self.assertNotIn("SUPER_SECRET_TMDB_KEY_999", "\n".join(captured.output))
