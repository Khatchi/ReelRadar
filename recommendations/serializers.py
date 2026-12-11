from rest_framework import serializers

from recommendations.models import Recommendation


class RecommendationSerializer(serializers.ModelSerializer):
    """
    Serializer for the Recommendation model.
    """

    class Meta:
        """Meta options for the RecommendationSerializer."""

        model = Recommendation

        fields = [
            'tmdb_id',
            'title',
            'popularity',
            'cached_at',
        ]
        read_only_fields = ['cached_at']
