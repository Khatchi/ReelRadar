from typing import Any

from rest_framework import serializers

from movies.models import Movie, Rating, Watchlist
from movies.services import get_or_fetch_movie


class MovieSerializer(serializers.ModelSerializer):
    """Serializer for the Movie model."""

    class Meta:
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
    """Serializer for the Rating model accepting tmdb_id and linking to Movie."""

    tmdb_id = serializers.IntegerField(source='movie_id')

    class Meta:
        model = Rating
        fields = [
            'id',
            'user',
            'tmdb_id',
            'rating',
            'timestamp',
        ]
        read_only_fields = ['id', 'user', 'timestamp']

    def create(self, validated_data: dict[str, Any]) -> Rating:
        tmdb_id = validated_data.pop('movie_id')
        user = self.context['request'].user
        movie = get_or_fetch_movie(tmdb_id)
        if Rating.objects.filter(user=user, movie=movie).exists():
            raise serializers.ValidationError({'tmdb_id': 'You have already rated this movie.'})
        return Rating.objects.create(user=user, movie=movie, **validated_data)

    def update(self, instance: Rating, validated_data: dict[str, Any]) -> Rating:
        validated_data.pop('movie_id', None)
        return super().update(instance, validated_data)


class WatchlistSerializer(serializers.ModelSerializer):
    """Serializer for the Watchlist model accepting tmdb_id and linking to Movie."""

    tmdb_id = serializers.IntegerField(source='movie_id')

    class Meta:
        model = Watchlist
        fields = [
            'id',
            'user',
            'tmdb_id',
            'added_at',
        ]
        read_only_fields = ['id', 'user', 'added_at']

    def create(self, validated_data: dict[str, Any]) -> Watchlist:
        tmdb_id = validated_data.pop('movie_id')
        user = self.context['request'].user
        movie = get_or_fetch_movie(tmdb_id)
        if Watchlist.objects.filter(user=user, movie=movie).exists():
            raise serializers.ValidationError(
                {'tmdb_id': 'This movie is already in your watchlist.'}
            )
        return Watchlist.objects.create(user=user, movie=movie)
