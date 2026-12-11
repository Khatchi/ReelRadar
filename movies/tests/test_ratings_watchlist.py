import unittest

from django.urls import reverse
from rest_framework import status

from movie_recommendation.testing import (
    BaseAPITestCase,
    create_movie,
    create_rating,
    create_user,
    create_watchlist_entry,
)
from movies.models import Rating, Watchlist


class RatingAndWatchlistTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.alice = create_user(email="alice@example.com", username="alice")
        self.bob = create_user(email="bob@example.com", username="bob")
        self.movie = create_movie(tmdb_id=550, title="Fight Club", release_year=1999)

    def test_anonymous_cannot_access_ratings_or_watchlist(self) -> None:
        self.assertEqual(
            self.client.get(reverse("rating-list")).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.get(reverse("watchlist-list")).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_create_rating_and_updates_movie_average_rating(self) -> None:
        self.authenticate(self.alice)
        resp1 = self.client.post(
            reverse("rating-list"),
            {"user": str(self.alice.user_id), "tmdb_id": 550, "rating": 8.0},
            format="json",
        )
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED)

        self.authenticate(self.bob)
        resp2 = self.client.post(
            reverse("rating-list"),
            {"user": str(self.bob.user_id), "tmdb_id": 550, "rating": 6.0},
            format="json",
        )
        self.assertEqual(resp2.status_code, status.HTTP_201_CREATED)

        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 7.0)

    def test_update_and_delete_own_rating(self) -> None:
        rating = create_rating(self.alice, tmdb_id=550, rating=7.0)
        self.authenticate(self.alice)
        url = reverse("rating-detail", kwargs={"pk": rating.pk})

        patch_resp = self.client.patch(url, {"rating": 9.0}, format="json")
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        rating.refresh_from_db()
        self.assertEqual(rating.rating, 9.0)

        del_resp = self.client.delete(url)
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Rating.objects.filter(pk=rating.pk).exists())

    def test_watchlist_crud_for_authenticated_user(self) -> None:
        self.authenticate(self.alice)
        create_resp = self.client.post(
            reverse("watchlist-list"),
            {"user": str(self.alice.user_id), "tmdb_id": 550},
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        entry_id = create_resp.data["id"]

        list_resp = self.client.get(reverse("watchlist-list"))
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_resp.data), 1)

        del_resp = self.client.delete(
            reverse("watchlist-detail", kwargs={"pk": entry_id})
        )
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Watchlist.objects.filter(pk=entry_id).exists())

    @unittest.expectedFailure
    def test_user_cannot_view_update_or_delete_other_users_rating(self) -> None:
        # Finding H2 (fixed in Stage 5): RatingViewSet does not scope queryset or enforce
        # object-level ownership, allowing IDOR across users.
        rating = create_rating(self.alice, tmdb_id=550, rating=8.0)
        self.authenticate(self.bob)
        url = reverse("rating-detail", kwargs={"pk": rating.pk})

        response = self.client.delete(url)

        self.assertIn(
            response.status_code,
            [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND],
        )

    @unittest.expectedFailure
    def test_user_cannot_view_update_or_delete_other_users_watchlist(self) -> None:
        # Finding H2 (fixed in Stage 5): WatchlistViewSet does not scope queryset or enforce
        # object-level ownership, allowing IDOR across users.
        entry = create_watchlist_entry(self.alice, tmdb_id=550)
        self.authenticate(self.bob)
        url = reverse("watchlist-detail", kwargs={"pk": entry.pk})

        response = self.client.delete(url)

        self.assertIn(
            response.status_code,
            [status.HTTP_403_FORBIDDEN, status.HTTP_404_NOT_FOUND],
        )

    @unittest.expectedFailure
    def test_average_rating_recalculated_on_rating_update(self) -> None:
        # Finding M1 (fixed in Stage 5): RatingViewSet only recalculates Movie.average_rating
        # in perform_create(), leaving it stale after PATCH/PUT.
        self.authenticate(self.alice)
        create_resp = self.client.post(
            reverse("rating-list"),
            {"user": str(self.alice.user_id), "tmdb_id": 550, "rating": 4.0},
            format="json",
        )
        rating_id = create_resp.data["id"]

        self.client.patch(
            reverse("rating-detail", kwargs={"pk": rating_id}),
            {"rating": 10.0},
            format="json",
        )
        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 10.0)

    @unittest.expectedFailure
    def test_average_rating_recalculated_on_rating_delete(self) -> None:
        # Finding M1 (fixed in Stage 5): RatingViewSet does not recalculate Movie.average_rating
        # on DELETE, leaving a stale average after removing ratings.
        self.authenticate(self.alice)
        create_resp = self.client.post(
            reverse("rating-list"),
            {"user": str(self.alice.user_id), "tmdb_id": 550, "rating": 8.0},
            format="json",
        )
        rating_id = create_resp.data["id"]

        self.client.delete(reverse("rating-detail", kwargs={"pk": rating_id}))
        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 0.0)

    def test_duplicate_rating_returns_400_not_500(self) -> None:
        create_rating(self.alice, tmdb_id=550, rating=8.0)
        self.authenticate(self.alice)

        response = self.client.post(
            reverse("rating-list"),
            {"user": str(self.alice.user_id), "tmdb_id": 550, "rating": 9.0},
            format="json",
        )

        self.assertIn(
            response.status_code,
            [status.HTTP_400_BAD_REQUEST, status.HTTP_409_CONFLICT],
        )

    def test_duplicate_watchlist_returns_400_not_500(self) -> None:
        create_watchlist_entry(self.alice, tmdb_id=550)
        self.authenticate(self.alice)

        response = self.client.post(
            reverse("watchlist-list"),
            {"user": str(self.alice.user_id), "tmdb_id": 550},
            format="json",
        )

        self.assertIn(
            response.status_code,
            [status.HTTP_400_BAD_REQUEST, status.HTTP_409_CONFLICT],
        )
