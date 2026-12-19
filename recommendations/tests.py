from unittest.mock import patch

from django.urls import reverse
from rest_framework import status

from movie_recommendation.testing import (
    BaseAPITestCase,
    build_tmdb_movie_list_item,
    create_movie,
    create_rating,
    create_user,
    create_watchlist_entry,
)
from movies.tmdb import TMDbError
from recommendations.services import (
    MAX_TMDB_CALLS_PER_REQUEST,
    _user_cache_key,
    build_taste_profile,
    get_recommendations_for_user,
    invalidate_user_recommendations,
)

GENRE_MAP = {
    18: "Drama",
    27: "Horror",
    28: "Action",
    878: "Science Fiction",
}


class RecommendationServiceTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create_user(email="taste@example.com", username="tasteuser")

    def test_taste_profile_weights_high_and_low_ratings_and_preferences(self) -> None:
        m1 = create_movie(tmdb_id=1, title="SciFi Hit", genres=["Science Fiction", "Drama"])
        m2 = create_movie(tmdb_id=2, title="Drama Hit", genres=["Drama"])
        m3 = create_movie(tmdb_id=3, title="Bad Horror", genres=["Horror"])
        m4 = create_movie(tmdb_id=4, title="Neutral Comedy", genres=["Comedy"])

        create_rating(self.user, movie=m1, rating=9)  # +4 Sci-Fi, +4 Drama
        create_rating(self.user, movie=m2, rating=8)  # +3 Drama
        create_rating(self.user, movie=m3, rating=2)  # -4 Horror
        create_rating(self.user, movie=m4, rating=5)  # 0 Comedy

        self.user.preferences = {"genres": ["Action"]}
        self.user.save(update_fields=["preferences"])

        profile = build_taste_profile(self.user)
        self.assertTrue(profile.is_personalized_eligible)
        self.assertEqual(profile.genre_weights["Drama"], 7.0)
        self.assertEqual(profile.genre_weights["Science Fiction"], 4.0)
        self.assertEqual(profile.genre_weights["Action"], 2.0)
        self.assertEqual(profile.genre_weights["Horror"], -4.0)
        self.assertNotIn("Comedy", profile.genre_weights)
        self.assertEqual(profile.top_genres, ["Drama", "Science Fiction", "Action"])

    @patch("recommendations.services.TMDbAPI.discover_movies")
    @patch("recommendations.services.TMDbAPI.get_movie_recommendations")
    @patch("recommendations.services.TMDbAPI.get_movie_genres", return_value=GENRE_MAP)
    def test_ranking_order_excludes_rated_and_watchlisted_and_penalizes_disliked_genres(
        self, _mock_genres, mock_seed_recs, mock_discover
    ) -> None:
        m1 = create_movie(tmdb_id=1, title="Great Drama", genres=["Drama"])
        m2 = create_movie(tmdb_id=2, title="Great SciFi", genres=["Science Fiction"])
        m3 = create_movie(tmdb_id=3, title="Terrible Horror", genres=["Horror"])
        m_wl = create_movie(tmdb_id=4, title="Watchlisted Film", genres=["Drama"])

        create_rating(self.user, movie=m1, rating=10)
        create_rating(self.user, movie=m2, rating=9)
        create_rating(self.user, movie=m3, rating=1)
        create_watchlist_entry(self.user, movie=m_wl)

        mock_seed_recs.side_effect = [
            [
                # Already rated -> must be excluded
                build_tmdb_movie_list_item(
                    tmdb_id=1, title="Great Drama", genre_ids=[18], popularity=99, vote_average=9.0
                ),
                # Already watchlisted -> must be excluded
                build_tmdb_movie_list_item(
                    tmdb_id=4,
                    title="Watchlisted Film",
                    genre_ids=[18],
                    popularity=99,
                    vote_average=9.0,
                ),
                # Top match: Drama + Sci-Fi + seed bonus
                build_tmdb_movie_list_item(
                    tmdb_id=100,
                    title="Top Pick",
                    genre_ids=[18, 878],
                    popularity=80.0,
                    vote_average=8.5,
                ),
                # Disliked Horror genre despite high popularity
                build_tmdb_movie_list_item(
                    tmdb_id=101,
                    title="Scary Movie",
                    genre_ids=[27],
                    popularity=95.0,
                    vote_average=8.0,
                ),
            ],
            [],
        ]
        mock_discover.return_value = [
            build_tmdb_movie_list_item(
                tmdb_id=102,
                title="Solid Drama",
                genre_ids=[18],
                popularity=70.0,
                vote_average=7.5,
            ),
        ]

        result = get_recommendations_for_user(self.user, limit=10)

        self.assertEqual(result["source"], "personalized")
        ids = [item["tmdb_id"] for item in result["results"]]
        self.assertNotIn(1, ids)
        self.assertNotIn(4, ids)
        # Top Pick (Drama + Sci-Fi + seed) > Solid Drama (Drama) > Scary Movie (penalized Horror)
        self.assertEqual(ids, [100, 102, 101])
        self.assertEqual(result["results"][0]["reason"], "Because you rated Great Drama highly")
        self.assertIn("Drama", result["results"][1]["reason"])

    @patch("recommendations.services.TMDbAPI.discover_movies")
    @patch("recommendations.services.TMDbAPI.get_movie_recommendations")
    @patch("recommendations.services.TMDbAPI.get_movie_genres", return_value=GENRE_MAP)
    def test_tmdb_call_cap_never_exceeds_maximum(
        self, mock_genres, mock_seed_recs, mock_discover
    ) -> None:
        # User has 8 high-rated movies, far exceeding MAX_SEED_MOVIES.
        for idx in range(1, 9):
            movie = create_movie(tmdb_id=idx, title=f"Fav {idx}", genres=["Drama"])
            create_rating(self.user, movie=movie, rating=9)

        mock_seed_recs.return_value = [
            build_tmdb_movie_list_item(tmdb_id=500, title="Rec One", genre_ids=[18]),
        ]
        mock_discover.return_value = [
            build_tmdb_movie_list_item(tmdb_id=501, title="Disc One", genre_ids=[18]),
        ]

        get_recommendations_for_user(self.user, limit=5)

        total_calls = (
            mock_genres.call_count
            + mock_seed_recs.call_count
            + mock_discover.call_count
        )
        self.assertLessEqual(total_calls, MAX_TMDB_CALLS_PER_REQUEST)
        self.assertEqual(mock_seed_recs.call_count, 3)

    def test_invalidate_user_recommendations_increments_version_atomically(self) -> None:
        key_v0 = _user_cache_key(self.user.user_id, 10)
        invalidate_user_recommendations(self.user.user_id)
        key_v1 = _user_cache_key(self.user.user_id, 10)
        invalidate_user_recommendations(self.user.user_id)
        key_v2 = _user_cache_key(self.user.user_id, 10)

        self.assertIn(":v0:", key_v0)
        self.assertIn(":v1:", key_v1)
        self.assertIn(":v2:", key_v2)


class RecommendationViewSetTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create_user(email="rec@example.com", username="recuser")

    @patch("recommendations.services.TMDbAPI.get_trending_movies")
    def test_anonymous_gets_popular_fallback(self, mock_trending) -> None:
        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=101, title="Movie A", popularity=90.0),
            build_tmdb_movie_list_item(tmdb_id=102, title="Movie B", popularity=75.0),
        ]

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["source"], "popular")
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(response.data["results"][0]["reason"], "Trending now")

    @patch("recommendations.services.TMDbAPI.get_trending_movies")
    def test_cold_start_user_gets_popular_fallback_excluding_rated_and_watchlisted(
        self, mock_trending
    ) -> None:
        m1 = create_movie(tmdb_id=101, title="Already Rated", genres=["Drama"])
        m2 = create_movie(tmdb_id=102, title="Watchlisted", genres=["Action"])
        create_rating(self.user, movie=m1, rating=8)
        create_watchlist_entry(self.user, movie=m2)

        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=101, title="Already Rated"),
            build_tmdb_movie_list_item(tmdb_id=102, title="Watchlisted"),
            build_tmdb_movie_list_item(tmdb_id=103, title="Fresh Trending"),
        ]
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["source"], "popular")
        self.assertEqual([r["tmdb_id"] for r in response.data["results"]], [103])

    @patch("recommendations.services.TMDbAPI.discover_movies")
    @patch("recommendations.services.TMDbAPI.get_movie_genres", return_value=GENRE_MAP)
    def test_user_preferences_enable_personalization_without_ratings(
        self, _mock_genres, mock_discover
    ) -> None:
        self.user.preferences = {"genres": ["Science Fiction"]}
        self.user.save(update_fields=["preferences"])
        mock_discover.return_value = [
            build_tmdb_movie_list_item(
                tmdb_id=603, title="The Matrix", genre_ids=[878], popularity=90.0
            ),
        ]
        self.authenticate(self.user)

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["source"], "personalized")
        self.assertEqual(
            response.data["results"][0]["reason"],
            "Matches your preferred genre: Science Fiction",
        )

    @patch("recommendations.services.TMDbAPI.get_trending_movies")
    @patch("recommendations.services.TMDbAPI.get_movie_recommendations")
    @patch("recommendations.services.TMDbAPI.get_movie_genres", return_value=GENRE_MAP)
    def test_personalized_tmdb_failure_degrades_to_popular_fallback(
        self, _mock_genres, mock_seed_recs, mock_trending
    ) -> None:
        for idx in range(1, 4):
            create_rating(
                self.user,
                movie=create_movie(tmdb_id=idx, title=f"M{idx}", genres=["Drama"]),
                rating=9,
            )
        mock_seed_recs.side_effect = TMDbError("upstream blip")
        mock_trending.return_value = [
            build_tmdb_movie_list_item(tmdb_id=999, title="Fallback Movie", genre_ids=[18]),
        ]
        self.authenticate(self.user)

        with patch(
            "recommendations.services.TMDbAPI.discover_movies",
            side_effect=TMDbError("upstream blip"),
        ):
            response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["source"], "popular")
        self.assertEqual([r["tmdb_id"] for r in response.data["results"]], [999])

    @patch("recommendations.services.TMDbAPI.get_trending_movies")
    def test_complete_tmdb_outage_returns_503_without_internal_details(
        self, mock_trending
    ) -> None:
        mock_trending.side_effect = TMDbError("sensitive upstream detail")

        response = self.client.get(reverse("v1:recommendation-list"))

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(response.data["error"]["code"], "service_unavailable")
        self.assertNotIn("sensitive upstream detail", str(response.data))

    @patch("recommendations.services.TMDbAPI.discover_movies")
    @patch("recommendations.services.TMDbAPI.get_movie_recommendations")
    @patch("recommendations.services.TMDbAPI.get_movie_genres", return_value=GENRE_MAP)
    def test_per_user_cache_and_invalidation_on_rating_change(
        self, _mock_genres, mock_seed_recs, mock_discover
    ) -> None:
        for idx in range(1, 4):
            create_rating(
                self.user,
                movie=create_movie(tmdb_id=idx, title=f"M{idx}", genres=["Drama"]),
                rating=9,
            )
        new_movie = create_movie(tmdb_id=500, title="New Candidate", genres=["Drama"])
        mock_seed_recs.return_value = [
            build_tmdb_movie_list_item(tmdb_id=500, title="New Candidate", genre_ids=[18]),
            build_tmdb_movie_list_item(tmdb_id=501, title="Other Candidate", genre_ids=[18]),
        ]
        mock_discover.return_value = []
        self.authenticate(self.user)

        first = self.client.get(reverse("v1:recommendation-list"))
        self.assertEqual(first.status_code, status.HTTP_200_OK)
        calls_after_first = mock_seed_recs.call_count

        # Second call hits per-user cache (zero additional TMDb calls)
        second = self.client.get(reverse("v1:recommendation-list"))
        self.assertEqual(second.status_code, status.HTTP_200_OK)
        self.assertEqual(mock_seed_recs.call_count, calls_after_first)

        # Rating movie 500 invalidates user cache and excludes 500 on next fetch
        rate_resp = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": new_movie.tmdb_id, "rating": 8},
            format="json",
        )
        self.assertEqual(rate_resp.status_code, status.HTTP_201_CREATED)

        third = self.client.get(reverse("v1:recommendation-list"))
        self.assertEqual(third.status_code, status.HTTP_200_OK)
        self.assertGreater(mock_seed_recs.call_count, calls_after_first)
        self.assertNotIn(500, [r["tmdb_id"] for r in third.data["results"]])

    def test_invalid_limit_returns_400_and_anonymous_post_returns_401(self) -> None:
        bad_limit = self.client.get(reverse("v1:recommendation-list"), {"limit": "abc"})
        self.assertEqual(bad_limit.status_code, status.HTTP_400_BAD_REQUEST)

        too_high = self.client.get(reverse("v1:recommendation-list"), {"limit": 99})
        self.assertEqual(too_high.status_code, status.HTTP_400_BAD_REQUEST)

        post_resp = self.client.post(reverse("v1:recommendation-list"), {}, format="json")
        self.assertEqual(post_resp.status_code, status.HTTP_401_UNAUTHORIZED)
