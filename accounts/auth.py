from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from accounts.schema import token_obtain_schema, token_refresh_schema


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Custom serializer for token pair authentication."""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token['username'] = user.username
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data['user_id'] = str(self.user.user_id)
        return data


@token_obtain_schema
class CustomTokenObtainPairView(TokenObtainPairView):
    """Custom view for token pair authentication with auth throttling."""

    serializer_class = CustomTokenObtainPairSerializer
    throttle_scope = 'auth'


@token_refresh_schema
class CustomTokenRefreshView(TokenRefreshView):
    """Token refresh view with auth throttling."""

    throttle_scope = 'auth'
