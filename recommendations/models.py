from django.db import models


class Recommendation(models.Model):
    """
    Model representing recommended movies for users.
    """

    tmdb_id = models.IntegerField(primary_key=True)

    title = models.CharField(max_length=255)

    popularity = models.FloatField()

    cached_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        """Return a string representation of the recommendation."""
        return f"Recommendation: {self.title} (TMDB ID: {self.tmdb_id})"

    class Meta:
        """Meta options for the Recommendation model."""

        ordering = ['-popularity']

        indexes = [
            models.Index(fields=['popularity']),
        ]
