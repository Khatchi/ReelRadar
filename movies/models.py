from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models


class Movie(models.Model):
    """
    Model representing movies from the TMDB API.
    """

    tmdb_id = models.IntegerField(primary_key=True)

    title = models.CharField(max_length=255)

    release_year = models.IntegerField(null=True, blank=True)

    overview = models.TextField(blank=True)

    poster_path = models.CharField(max_length=255, blank=True)

    genres = models.JSONField(default=list)

    average_rating = models.FloatField(default=0.0)

    popularity = models.FloatField(default=0.0)

    cached_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        """returns a string representation of the movie."""
        return f"{self.title} ({self.release_year})"

    class Meta:
        """Meta options for the movie model."""

        ordering = ['-release_year']
        indexes = [
            models.Index(fields=['title']),
            models.Index(fields=['release_year']),
        ]


class Rating(models.Model):
    """
    Model representing user ratings for movies.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ratings',
    )

    movie = models.ForeignKey(
        Movie,
        on_delete=models.CASCADE,
        related_name='ratings',
    )

    rating = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(1), MaxValueValidator(10)],
    )

    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        """returns a string representation of the rating."""
        return f"Rating by {self.user.username} for TMDB ID {self.movie_id}: {self.rating}"

    class Meta:
        """Meta options for the Rating model."""

        constraints = [
            models.UniqueConstraint(
                fields=['user', 'movie'],
                name='unique_user_movie_rating',
            ),
            models.CheckConstraint(
                condition=models.Q(rating__gte=1, rating__lte=10),
                name='rating_between_1_and_10',
            ),
        ]

        ordering = ['-timestamp']

        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['movie']),
            models.Index(fields=['rating']),
        ]


class Watchlist(models.Model):
    """
    Model representing a user's watchlist for movies.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='watchlists',
    )

    movie = models.ForeignKey(
        Movie,
        on_delete=models.CASCADE,
        related_name='watchlists',
    )

    added_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        """returns a string representation of the watchlist entry."""
        return f"Watchlist entry for {self.user.username} - TMDB ID {self.movie_id}"

    class Meta:
        """Meta options for the Watchlist model."""

        constraints = [
            models.UniqueConstraint(
                fields=['user', 'movie'],
                name='unique_user_movie_watchlist',
            ),
        ]

        ordering = ['-added_at']

        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['movie']),
        ]
