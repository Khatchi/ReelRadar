from rest_framework import serializers

from movies.models import Movie, Rating, Watchlist


class MovieSerializer(serializers.ModelSerializer):
    """
    Serializer for the Movie model.
    """

    class Meta:
        """Meta options for the MovieSerializer."""

        model = Movie

        fields = [
            'tmdb_id',
            'title',
            'release_year',
            'overview',
            'poster_path',
            'genres',
            'average_rating',
            'popularity',
            'cached_at',
        ]
        read_only_fields = ['cached_at']


class RatingSerializer(serializers.ModelSerializer):
    """
    Serializer for the Rating model.
    """

    class Meta:
        """Meta options for the RatingSerializer."""

        model = Rating

        fields = [
            'id',
            'user',
            'tmdb_id',
            'rating',
            'timestamp',
        ]
        read_only_fields = ['id', 'timestamp']


class WatchlistSerializer(serializers.ModelSerializer):
    """
    Serializer for the Watchlist model.
    """

    class Meta:
        """Meta options for the WatchlistSerializer."""

        model = Watchlist

        fields = [
            'id',
            'user',
            'tmdb_id',
            'added_at',
        ]
        read_only_fields = ['id', 'added_at']
