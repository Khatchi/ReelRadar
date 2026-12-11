from datetime import timedelta

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase
from django.utils import timezone


class MovieForeignKeyMigrationTests(TransactionTestCase):
    """Verify 0003 -> 0004 -> 0005 safely migrates existing rows without network calls."""

    def setUp(self) -> None:
        super().setUp()
        self.executor = MigrationExecutor(connection)

    def tearDown(self) -> None:
        # Ensure schema is always restored to latest migration state for subsequent tests.
        self.executor = MigrationExecutor(connection)
        self.executor.migrate([("movies", "0005_finalize_movie_fk_and_constraints")])
        super().tearDown()

    def test_backfill_links_existing_movie_and_creates_expired_placeholder_for_missing(
        self,
    ) -> None:
        self.executor.migrate([("movies", "0002_alter_movie_release_year")])
        old_apps = self.executor.loader.project_state(
            [("movies", "0002_alter_movie_release_year"), ("accounts", "0001_initial")]
        ).apps

        User = old_apps.get_model("accounts", "User")
        Movie = old_apps.get_model("movies", "Movie")
        Rating = old_apps.get_model("movies", "Rating")
        Watchlist = old_apps.get_model("movies", "Watchlist")

        user = User.objects.create(username="miguser", email="mig@example.com")
        Movie.objects.create(tmdb_id=550, title="Fight Club", release_year=1999)
        Rating.objects.create(user=user, tmdb_id=550, rating=9.0)
        Watchlist.objects.create(user=user, tmdb_id=999)

        self.executor = MigrationExecutor(connection)
        self.executor.migrate([("movies", "0005_finalize_movie_fk_and_constraints")])
        new_apps = self.executor.loader.project_state(
            [("movies", "0005_finalize_movie_fk_and_constraints")]
        ).apps

        NewMovie = new_apps.get_model("movies", "Movie")
        NewRating = new_apps.get_model("movies", "Rating")
        NewWatchlist = new_apps.get_model("movies", "Watchlist")

        rating = NewRating.objects.get()
        self.assertEqual(rating.movie_id, 550)

        watchlist = NewWatchlist.objects.get()
        self.assertEqual(watchlist.movie_id, 999)

        placeholder = NewMovie.objects.get(tmdb_id=999)
        self.assertEqual(placeholder.title, "TMDB Movie 999")
        self.assertIsNone(placeholder.release_year)
        self.assertLess(placeholder.cached_at, timezone.now() - timedelta(hours=24))

    def test_backfill_raises_clear_error_on_invalid_tmdb_id_without_deleting_rows(
        self,
    ) -> None:
        self.executor.migrate([("movies", "0003_add_nullable_movie_fk")])
        old_apps = self.executor.loader.project_state(
            [("movies", "0003_add_nullable_movie_fk"), ("accounts", "0001_initial")]
        ).apps

        User = old_apps.get_model("accounts", "User")
        Rating = old_apps.get_model("movies", "Rating")

        user = User.objects.create(username="badmig", email="badmig@example.com")
        bad_rating = Rating.objects.create(user=user, tmdb_id=-5, rating=5.0)

        self.executor = MigrationExecutor(connection)
        with self.assertRaises(RuntimeError) as ctx:
            self.executor.migrate([("movies", "0004_backfill_movie_fk")])

        self.assertIn(f"Rating(id={bad_rating.id}, tmdb_id=-5)", str(ctx.exception))
        # Row must NOT have been silently deleted.
        self.assertTrue(Rating.objects.filter(pk=bad_rating.pk).exists())

        # Clean up the invalid test row so tearDown can migrate forward cleanly.
        Rating.objects.filter(pk=bad_rating.pk).delete()
