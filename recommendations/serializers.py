from rest_framework import serializers


class RecommendationItemSerializer(serializers.Serializer):
    tmdb_id = serializers.IntegerField()
    title = serializers.CharField()
    release_year = serializers.IntegerField(allow_null=True)
    poster_path = serializers.CharField(allow_blank=True)
    genres = serializers.ListField(child=serializers.CharField())
    popularity = serializers.FloatField()
    vote_average = serializers.FloatField()
    score = serializers.FloatField()
    reason = serializers.CharField()


class RecommendationResponseSerializer(serializers.Serializer):
    source = serializers.ChoiceField(choices=['personalized', 'popular'])
    count = serializers.IntegerField()
    results = RecommendationItemSerializer(many=True)
