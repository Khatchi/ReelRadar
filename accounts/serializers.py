from typing import Any

from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from accounts.models import User


class UserSerializer(serializers.ModelSerializer):
    """Serializer for the User model."""

    password = serializers.CharField(write_only=True, min_length=8)

    class Meta:
        model = User
        fields = [
            'user_id',
            'username',
            'email',
            'password',
            'first_name',
            'last_name',
            'phone_number',
            'preferences',
            'is_active',
            'date_joined',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['user_id', 'date_joined', 'created_at', 'updated_at']

    def get_fields(self) -> dict[str, serializers.Field]:
        fields = super().get_fields()
        request = self.context.get('request')
        if not (request and request.user and request.user.is_staff):
            fields['is_active'].read_only = True
        return fields

    def validate_password(self, value: str) -> str:
        validate_password(value, user=self.instance)
        return value

    def create(self, validated_data: dict[str, Any]) -> User:
        return User.objects.create_user(**validated_data)

    def update(self, instance: User, validated_data: dict[str, Any]) -> User:
        password = validated_data.pop('password', None)
        instance = super().update(instance, validated_data)
        if password:
            instance.set_password(password)
            instance.save(update_fields=['password'])
        return instance


class RegisterSerializer(serializers.ModelSerializer):
    """Public registration serializer creating a standard non-staff user."""

    password = serializers.CharField(write_only=True)
    password_confirm = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = [
            'user_id',
            'username',
            'email',
            'password',
            'password_confirm',
        ]
        read_only_fields = ['user_id']

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs['password'] != attrs['password_confirm']:
            raise serializers.ValidationError({'password_confirm': 'Passwords do not match.'})
        candidate_user = User(username=attrs.get('username', ''), email=attrs.get('email', ''))
        validate_password(attrs['password'], user=candidate_user)
        return attrs

    def create(self, validated_data: dict[str, Any]) -> User:
        validated_data.pop('password_confirm')
        return User.objects.create_user(
            username=validated_data['username'],
            email=validated_data['email'],
            password=validated_data['password'],
        )


class CurrentUserSerializer(serializers.ModelSerializer):
    """Profile serializer for /api/auth/me/ exposing only safe user-editable fields."""

    class Meta:
        model = User
        fields = [
            'user_id',
            'username',
            'email',
            'first_name',
            'last_name',
            'phone_number',
            'preferences',
            'date_joined',
            'created_at',
            'updated_at',
        ]
        read_only_fields = ['user_id', 'email', 'date_joined', 'created_at', 'updated_at']


class LogoutSerializer(serializers.Serializer):
    """Validates a refresh token for blacklisting on logout."""

    refresh = serializers.CharField()


class PasswordChangeSerializer(serializers.Serializer):
    """Validates old and new passwords for authenticated password change."""

    old_password = serializers.CharField(write_only=True)
    new_password = serializers.CharField(write_only=True)
    new_password_confirm = serializers.CharField(write_only=True)

    def validate_old_password(self, value: str) -> str:
        user = self.context['request'].user
        if not user.check_password(value):
            raise serializers.ValidationError('Old password is incorrect.')
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if attrs['new_password'] != attrs['new_password_confirm']:
            raise serializers.ValidationError(
                {'new_password_confirm': 'New passwords do not match.'}
            )
        validate_password(attrs['new_password'], user=self.context['request'].user)
        return attrs
