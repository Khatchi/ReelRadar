from unittest.mock import patch

from django.db import IntegrityError, transaction
from django.urls import reverse
from rest_framework import status

from movie_recommendation.testing import (
    BaseAPITestCase,
    build_tmdb_movie_detail,
    create_movie,
    create_rating,
    create_user,
    create_watchlist_entry,
)
from movies.models import Movie, Rating, Watchlist
from movies.tmdb import TMDbError, TMDbNotFoundError


class RatingAndWatchlistTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.alice = create_user(email="alice@example.com", username="alice")
        self.bob = create_user(email="bob@example.com", username="bob")
        self.staff = create_user(
            email="staff@example.com",
            username="staffuser",
            is_staff=True,
        )
        self.movie = create_movie(tmdb_id=550, title="Fight Club", release_year=1999)

    def test_anonymous_cannot_access_ratings_or_watchlist(self) -> None:
        self.assertEqual(
            self.client.get(reverse("v1:rating-list")).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            self.client.get(reverse("v1:watchlist-list")).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_rating_boundary_validation(self) -> None:
        self.authenticate(self.alice)
        url = reverse("v1:rating-list")

        for invalid_value in (0, 11, -1, 5.5, "eight"):
            resp = self.client.post(
                url,
                {"tmdb_id": 550, "rating": invalid_value},
                format="json",
            )
            self.assertEqual(
                resp.status_code,
                status.HTTP_400_BAD_REQUEST,
                f"Expected 400 for rating={invalid_value!r}",
            )

        min_resp = self.client.post(url, {"tmdb_id": 550, "rating": 1}, format="json")
        self.assertEqual(min_resp.status_code, status.HTTP_201_CREATED)

        self.authenticate(self.bob)
        max_resp = self.client.post(url, {"tmdb_id": 550, "rating": 10}, format="json")
        self.assertEqual(max_resp.status_code, status.HTTP_201_CREATED)

    def test_rating_db_check_constraint_enforces_1_to_10(self) -> None:
        for invalid in (0, 11):
            with self.assertRaises(IntegrityError):
                with transaction.atomic():
                    Rating.objects.create(
                        user=self.alice,
                        movie=self.movie,
                        rating=invalid,
                    )

    def test_create_rating_and_updates_movie_average_rating(self) -> None:
        self.authenticate(self.alice)
        resp1 = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": 550, "rating": 8},
            format="json",
        )
        self.assertEqual(resp1.status_code, status.HTTP_201_CREATED)
        self.assertEqual(resp1.data["user"], self.alice.user_id)

        self.authenticate(self.bob)
        resp2 = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": 550, "rating": 6},
            format="json",
        )
        self.assertEqual(resp2.status_code, status.HTTP_201_CREATED)

        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 7.0)

    def test_spoofed_user_field_is_ignored_on_rating_and_watchlist_create(self) -> None:
        self.authenticate(self.alice)
        rating_resp = self.client.post(
            reverse("v1:rating-list"),
            {"user": str(self.bob.user_id), "tmdb_id": 550, "rating": 9},
            format="json",
        )
        self.assertEqual(rating_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Rating.objects.get(pk=rating_resp.data["id"]).user, self.alice)

        wl_resp = self.client.post(
            reverse("v1:watchlist-list"),
            {"user": str(self.bob.user_id), "tmdb_id": 550},
            format="json",
        )
        self.assertEqual(wl_resp.status_code, status.HTTP_201_CREATED)
        self.assertEqual(Watchlist.objects.get(pk=wl_resp.data["id"]).user, self.alice)

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_rating_uncached_movie_fetches_and_links_movie(self, mock_details) -> None:
        mock_details.return_value = build_tmdb_movie_detail(
            tmdb_id=603, title="The Matrix", release_date="1999-03-31"
        )
        self.authenticate(self.alice)

        response = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": 603, "rating": 9},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(Movie.objects.filter(tmdb_id=603).exists())
        rating = Rating.objects.get(pk=response.data["id"])
        self.assertEqual(rating.movie_id, 603)

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_rating_nonexistent_or_unavailable_movie_returns_404_and_503(
        self, mock_details
    ) -> None:
        self.authenticate(self.alice)

        mock_details.side_effect = TMDbNotFoundError("missing")
        not_found = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": 999999, "rating": 7},
            format="json",
        )
        self.assertEqual(not_found.status_code, status.HTTP_404_NOT_FOUND)

        mock_details.side_effect = TMDbError("down")
        unavailable = self.client.post(
            reverse("v1:watchlist-list"),
            {"tmdb_id": 888888},
            format="json",
        )
        self.assertEqual(unavailable.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)

    def test_update_and_delete_own_rating(self) -> None:
        rating = create_rating(self.alice, movie=self.movie, rating=7)
        self.authenticate(self.alice)
        url = reverse("v1:rating-detail", kwargs={"pk": rating.pk})

        patch_resp = self.client.patch(url, {"rating": 9}, format="json")
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        rating.refresh_from_db()
        self.assertEqual(rating.rating, 9)

        del_resp = self.client.delete(url)
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Rating.objects.filter(pk=rating.pk).exists())

    def test_watchlist_crud_for_authenticated_user(self) -> None:
        self.authenticate(self.alice)
        create_resp = self.client.post(
            reverse("v1:watchlist-list"),
            {"tmdb_id": 550},
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        entry_id = create_resp.data["id"]

        list_resp = self.client.get(reverse("v1:watchlist-list"))
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(list_resp.data["count"], 1)
        self.assertEqual(len(list_resp.data["results"]), 1)

        del_resp = self.client.delete(
            reverse("v1:watchlist-detail", kwargs={"pk": entry_id})
        )
        self.assertEqual(del_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Watchlist.objects.filter(pk=entry_id).exists())

    def test_user_cannot_view_update_or_delete_other_users_rating(self) -> None:
        rating = create_rating(self.alice, movie=self.movie, rating=8)
        self.authenticate(self.bob)
        url = reverse("v1:rating-detail", kwargs={"pk": rating.pk})

        self.assertEqual(self.client.get(reverse("v1:rating-list")).data["results"], [])
        self.assertEqual(self.client.get(url).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.client.patch(url, {"rating": 1}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(self.client.delete(url).status_code, status.HTTP_404_NOT_FOUND)

    def test_user_cannot_view_update_or_delete_other_users_watchlist(self) -> None:
        entry = create_watchlist_entry(self.alice, movie=self.movie)
        self.authenticate(self.bob)
        url = reverse("v1:watchlist-detail", kwargs={"pk": entry.pk})

        self.assertEqual(self.client.get(reverse("v1:watchlist-list")).data["results"], [])
        self.assertEqual(self.client.get(url).status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(
            self.client.patch(url, {"tmdb_id": 550}, format="json").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(self.client.delete(url).status_code, status.HTTP_404_NOT_FOUND)

    def test_staff_can_view_all_ratings_and_watchlists(self) -> None:
        create_rating(self.alice, movie=self.movie, rating=8)
        create_rating(self.bob, movie=self.movie, rating=6)
        create_watchlist_entry(self.alice, movie=self.movie)
        self.authenticate(self.staff)

        self.assertEqual(self.client.get(reverse("v1:rating-list")).data["count"], 2)
        self.assertEqual(self.client.get(reverse("v1:watchlist-list")).data["count"], 1)

    def test_average_rating_recalculated_on_rating_update(self) -> None:
        self.authenticate(self.alice)
        create_resp = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": 550, "rating": 4},
            format="json",
        )
        rating_id = create_resp.data["id"]

        self.client.patch(
            reverse("v1:rating-detail", kwargs={"pk": rating_id}),
            {"rating": 10},
            format="json",
        )
        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 10.0)

    def test_average_rating_recalculated_on_rating_delete(self) -> None:
        self.authenticate(self.alice)
        create_resp = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": 550, "rating": 8},
            format="json",
        )
        rating_id = create_resp.data["id"]

        self.client.delete(reverse("v1:rating-detail", kwargs={"pk": rating_id}))
        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 0.0)

    def test_average_rating_accurate_across_multiple_updates_and_deletes(self) -> None:
        charlie = create_user(email="charlie@example.com", username="charlie")

        self.authenticate(self.alice)
        r1 = self.client.post(
            reverse("v1:rating-list"), {"tmdb_id": 550, "rating": 4}, format="json"
        ).data["id"]
        self.authenticate(self.bob)
        r2 = self.client.post(
            reverse("v1:rating-list"), {"tmdb_id": 550, "rating": 8}, format="json"
        ).data["id"]
        self.authenticate(charlie)
        self.client.post(
            reverse("v1:rating-list"), {"tmdb_id": 550, "rating": 9}, format="json"
        )
        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 7.0)

        self.authenticate(self.alice)
        self.client.patch(
            reverse("v1:rating-detail", kwargs={"pk": r1}), {"rating": 10}, format="json"
        )
        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 9.0)

        self.authenticate(self.bob)
        self.client.delete(reverse("v1:rating-detail", kwargs={"pk": r2}))
        self.movie.refresh_from_db()
        self.assertAlmostEqual(self.movie.average_rating, 9.5)

    def test_duplicate_rating_returns_400_not_500(self) -> None:
        create_rating(self.alice, movie=self.movie, rating=8)
        self.authenticate(self.alice)

        response = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": 550, "rating": 9},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_duplicate_watchlist_returns_400_not_500(self) -> None:
        create_watchlist_entry(self.alice, movie=self.movie)
        self.authenticate(self.alice)

        response = self.client.post(
            reverse("v1:watchlist-list"),
            {"tmdb_id": 550},
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_rating_and_watchlist_filters(self) -> None:
        movie2 = create_movie(tmdb_id=603, title="The Matrix", release_year=1999)
        create_rating(self.alice, movie=self.movie, rating=4)
        create_rating(self.alice, movie=movie2, rating=9)
        create_watchlist_entry(self.alice, movie=self.movie)
        create_watchlist_entry(self.alice, movie=movie2)
        self.authenticate(self.alice)

        by_movie = self.client.get(reverse("v1:rating-list"), {"tmdb_id": 603})
        self.assertEqual(by_movie.data["count"], 1)
        self.assertEqual(by_movie.data["results"][0]["tmdb_id"], 603)

        by_score = self.client.get(
            reverse("v1:rating-list"), {"min_rating": 5, "max_rating": 10}
        )
        self.assertEqual(by_score.data["count"], 1)
        self.assertEqual(by_score.data["results"][0]["rating"], 9)

        wl_by_movie = self.client.get(reverse("v1:watchlist-list"), {"tmdb_id": 550})
        self.assertEqual(wl_by_movie.data["count"], 1)
        self.assertEqual(wl_by_movie.data["results"][0]["tmdb_id"], 550)
