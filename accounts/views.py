from rest_framework import permissions, viewsets
from rest_framework.exceptions import PermissionDenied

from accounts.models import User
from accounts.serializers import UserSerializer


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
        """
        Restrict regular users to their own profile; admins can see all users.
        """
        if self.request.user.is_staff:
            return User.objects.all()
        return User.objects.filter(user_id=self.request.user.user_id)

    def perform_create(self, serializer):
        """
        Ensure only admins can create users.
        """
        if not self.request.user.is_staff:
            raise PermissionDenied("Only admins can create users.")
        serializer.save()

    def perform_update(self, serializer):
        """
        Allow users to update their own profile; admins can update any user.
        """
        if not self.request.user.is_staff and str(self.request.user.user_id) != str(
            self.kwargs.get('pk')
        ):
            raise PermissionDenied("You can only update your own profile.")
        serializer.save()

    def perform_destroy(self, instance):
        """
        Ensure only admins can delete users.
        """
        if not self.request.user.is_staff:
            raise PermissionDenied("Only admins can delete users.")
        instance.delete()
