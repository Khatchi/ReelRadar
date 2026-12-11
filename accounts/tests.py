import unittest

from django.urls import reverse
from rest_framework import status

from accounts.models import User
from movie_recommendation.testing import BaseAPITestCase, create_user


class JWTAuthTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.password = "StrongPass123!"
        self.user = create_user(
            email="alice@example.com",
            username="alice",
            password=self.password,
        )

    def test_jwt_login_with_email_returns_tokens_and_user_id(self) -> None:
        response = self.client.post(
            reverse("token_obtain_pair"),
            {"email": self.user.email, "password": self.password},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user_id"], str(self.user.user_id))

    def test_jwt_login_invalid_credentials_returns_401(self) -> None:
        response = self.client.post(
            reverse("token_obtain_pair"),
            {"email": self.user.email, "password": "WrongPassword!"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_jwt_refresh_returns_new_access_token(self) -> None:
        login = self.client.post(
            reverse("token_obtain_pair"),
            {"email": self.user.email, "password": self.password},
            format="json",
        )
        response = self.client.post(
            reverse("token_refresh"),
            {"refresh": login.data["refresh"]},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)


class UserViewSetTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create_user(email="alice@example.com", username="alice")
        self.other = create_user(email="bob@example.com", username="bob")
        self.staff = create_user(
            email="admin@example.com",
            username="admin",
            is_staff=True,
        )

    def test_anonymous_cannot_access_users_endpoint(self) -> None:
        response = self.client.get(reverse("user-list"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_regular_user_list_returns_only_self(self) -> None:
        self.authenticate(self.user)
        response = self.client.get(reverse("user-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["user_id"], str(self.user.user_id))

    def test_regular_user_can_retrieve_and_update_own_profile(self) -> None:
        self.authenticate(self.user)
        url = reverse("user-detail", kwargs={"pk": self.user.user_id})

        get_resp = self.client.get(url)
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(get_resp.data["email"], self.user.email)

        patch_resp = self.client.patch(url, {"first_name": "Alice"}, format="json")
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Alice")

    def test_regular_user_cannot_create_user(self) -> None:
        self.authenticate(self.user)
        response = self.client.post(
            reverse("user-list"),
            {
                "username": "newbie",
                "email": "newbie@example.com",
                "password": "NewPassword123!",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_regular_user_cannot_delete_self_or_other_user(self) -> None:
        self.authenticate(self.user)
        own_resp = self.client.delete(
            reverse("user-detail", kwargs={"pk": self.user.user_id})
        )
        self.assertEqual(own_resp.status_code, status.HTTP_403_FORBIDDEN)

        other_resp = self.client.delete(
            reverse("user-detail", kwargs={"pk": self.other.user_id})
        )
        self.assertEqual(other_resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_staff_can_list_create_update_and_delete_users(self) -> None:
        self.authenticate(self.staff)

        list_resp = self.client.get(reverse("user-list"))
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(list_resp.data), 3)

        create_resp = self.client.post(
            reverse("user-list"),
            {
                "username": "charlie",
                "email": "charlie@example.com",
                "password": "CharliePass123!",
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        created_id = create_resp.data["user_id"]

        patch_resp = self.client.patch(
            reverse("user-detail", kwargs={"pk": created_id}),
            {"last_name": "Chaplin"},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)

        delete_resp = self.client.delete(
            reverse("user-detail", kwargs={"pk": created_id})
        )
        self.assertEqual(delete_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(User.objects.filter(user_id=created_id).exists())

    def test_password_is_hashed_on_create_and_update(self) -> None:
        self.authenticate(self.staff)
        raw_initial = "InitialPass123!"
        create_resp = self.client.post(
            reverse("user-list"),
            {
                "username": "hasheduser",
                "email": "hashed@example.com",
                "password": raw_initial,
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_201_CREATED)
        created = User.objects.get(email="hashed@example.com")
        self.assertNotEqual(created.password, raw_initial)
        self.assertTrue(created.check_password(raw_initial))

        raw_updated = "UpdatedPass456!"
        patch_resp = self.client.patch(
            reverse("user-detail", kwargs={"pk": created.user_id}),
            {"password": raw_updated},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        created.refresh_from_db()
        self.assertNotEqual(created.password, raw_updated)
        self.assertTrue(created.check_password(raw_updated))

    @unittest.expectedFailure
    def test_regular_user_cannot_modify_is_active(self) -> None:
        # Finding H6 (fixed in Stage 4): UserSerializer exposes is_active as writable,
        # allowing regular users to deactivate their own account.
        self.authenticate(self.user)
        response = self.client.patch(
            reverse("user-detail", kwargs={"pk": self.user.user_id}),
            {"is_active": False},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
