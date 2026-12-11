from rest_framework import generics, permissions, status, viewsets
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken

from accounts.models import User
from accounts.schema import (
    current_user_schema,
    logout_schema,
    password_change_schema,
    register_schema,
    user_viewset_schema,
)
from accounts.serializers import (
    CurrentUserSerializer,
    LogoutSerializer,
    PasswordChangeSerializer,
    RegisterSerializer,
    UserSerializer,
)


@user_viewset_schema
class UserViewSet(viewsets.ModelViewSet):
    """
    ViewSet for viewing and editing users.
    - Regular users can retrieve and update their own profile.
    - Staff users can list, create, update, and delete any user.
    """

    serializer_class = UserSerializer
    permission_classes = [permissions.IsAuthenticated]
    queryset = User.objects.all()

    def get_queryset(self):
        if self.request.user.is_staff:
            return User.objects.all()
        return User.objects.filter(user_id=self.request.user.user_id)

    def perform_create(self, serializer):
        if not self.request.user.is_staff:
            raise PermissionDenied("Only admins can create users.")
        serializer.save()

    def perform_update(self, serializer):
        if not self.request.user.is_staff and str(self.request.user.user_id) != str(
            self.kwargs.get('pk')
        ):
            raise PermissionDenied("You can only update your own profile.")
        serializer.save()

    def perform_destroy(self, instance):
        if not self.request.user.is_staff:
            raise PermissionDenied("Only admins can delete users.")
        instance.delete()


@register_schema
class RegisterView(generics.CreateAPIView):
    """Public registration endpoint."""

    serializer_class = RegisterSerializer
    permission_classes = [permissions.AllowAny]
    throttle_scope = 'auth'


@logout_schema
class LogoutView(APIView):
    """Blacklist the supplied refresh token to log out a session."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request) -> Response:
        serializer = LogoutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        try:
            token = RefreshToken(serializer.validated_data['refresh'])
            token.blacklist()
        except TokenError:
            raise ValidationError({'refresh': ['Invalid or expired refresh token.']}) from None
        return Response(status=status.HTTP_205_RESET_CONTENT)


@current_user_schema
class CurrentUserView(generics.RetrieveUpdateAPIView):
    """Retrieve or partially update the authenticated user's profile."""

    serializer_class = CurrentUserSerializer
    permission_classes = [permissions.IsAuthenticated]
    http_method_names = ['get', 'patch', 'head', 'options']

    def get_object(self) -> User:
        return self.request.user


@password_change_schema
class PasswordChangeView(APIView):
    """Change the authenticated user's password and revoke all outstanding refresh tokens."""

    permission_classes = [permissions.IsAuthenticated]

    def post(self, request) -> Response:
        serializer = PasswordChangeSerializer(data=request.data, context={'request': request})
        serializer.is_valid(raise_exception=True)

        user = request.user
        user.set_password(serializer.validated_data['new_password'])
        user.save(update_fields=['password'])

        for token in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=token)

        return Response({'detail': 'Password updated successfully.'}, status=status.HTTP_200_OK)
