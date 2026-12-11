from django.conf import settings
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

    tmdb_id = models.IntegerField()

    rating = models.FloatField()

    timestamp = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        """returns a string representation of the rating."""
        return f"Rating by {self.user.username} for TMDB ID {self.tmdb_id}: {self.rating}"

    class Meta:
        """Meta options for the Rating model."""

        unique_together = ('user', 'tmdb_id')

        ordering = ['-timestamp']

        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['tmdb_id']),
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

    tmdb_id = models.IntegerField()

    added_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        """returns a string representation of the watchlist entry."""
        return f"Watchlist entry for {self.user.username} - TMDB ID {self.tmdb_id}"

    class Meta:
        """Meta options for the Watchlist model."""

        unique_together = ('user', 'tmdb_id')

        ordering = ['-added_at']

        indexes = [
            models.Index(fields=['user']),
            models.Index(fields=['tmdb_id']),
        ]
