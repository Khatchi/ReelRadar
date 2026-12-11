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

    def _login(self, email: str | None = None, password: str | None = None):
        return self.client.post(
            reverse("v1:token_obtain_pair"),
            {
                "email": email or self.user.email,
                "password": password or self.password,
            },
            format="json",
        )

    def test_jwt_login_with_email_returns_tokens_and_user_id(self) -> None:
        response = self._login()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIn("access", response.data)
        self.assertIn("refresh", response.data)
        self.assertEqual(response.data["user_id"], str(self.user.user_id))

    def test_jwt_login_invalid_credentials_returns_401(self) -> None:
        response = self._login(password="WrongPassword!")
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_jwt_refresh_rotates_and_blacklists_old_token(self) -> None:
        login = self._login()
        old_refresh = login.data["refresh"]

        refresh_resp = self.client.post(
            reverse("v1:token_refresh"),
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_resp.data)
        self.assertIn("refresh", refresh_resp.data)
        self.assertNotEqual(refresh_resp.data["refresh"], old_refresh)

        reuse_resp = self.client.post(
            reverse("v1:token_refresh"),
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(reuse_resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_blacklists_refresh_token_and_prevents_reuse(self) -> None:
        login = self._login()
        refresh_token = login.data["refresh"]
        self.authenticate(self.user)

        logout_resp = self.client.post(
            reverse("v1:auth-logout"),
            {"refresh": refresh_token},
            format="json",
        )
        self.assertEqual(logout_resp.status_code, status.HTTP_205_RESET_CONTENT)

        reuse_resp = self.client.post(
            reverse("v1:token_refresh"),
            {"refresh": refresh_token},
            format="json",
        )
        self.assertEqual(reuse_resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_with_invalid_or_missing_token_returns_400(self) -> None:
        self.authenticate(self.user)

        missing_resp = self.client.post(reverse("v1:auth-logout"), {}, format="json")
        self.assertEqual(missing_resp.status_code, status.HTTP_400_BAD_REQUEST)

        invalid_resp = self.client.post(
            reverse("v1:auth-logout"),
            {"refresh": "not-a-valid-jwt"},
            format="json",
        )
        self.assertEqual(invalid_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_logout_requires_authentication(self) -> None:
        response = self.client.post(
            reverse("v1:auth-logout"),
            {"refresh": "some-token"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_auth_login_throttling_returns_429(self) -> None:
        url = reverse("v1:token_obtain_pair")
        for _ in range(10):
            resp = self.client.post(
                url,
                {"email": self.user.email, "password": "WrongPassword!"},
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

        throttled = self.client.post(
            url,
            {"email": self.user.email, "password": "WrongPassword!"},
            format="json",
        )
        self.assertEqual(throttled.status_code, status.HTTP_429_TOO_MANY_REQUESTS)


class RegisterTests(BaseAPITestCase):
    def test_public_registration_creates_non_staff_user_with_hashed_password(self) -> None:
        raw_password = "UniqueStrongPass!99"
        response = self.client.post(
            reverse("v1:auth-register"),
            {
                "username": "newuser",
                "email": "newuser@example.com",
                "password": raw_password,
                "password_confirm": raw_password,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertNotIn("password", response.data)

        created = User.objects.get(email="newuser@example.com")
        self.assertFalse(created.is_staff)
        self.assertFalse(created.is_superuser)
        self.assertTrue(created.is_active)
        self.assertNotEqual(created.password, raw_password)
        self.assertTrue(created.check_password(raw_password))

    def test_registration_ignores_privilege_escalation_fields(self) -> None:
        response = self.client.post(
            reverse("v1:auth-register"),
            {
                "username": "sneaky",
                "email": "sneaky@example.com",
                "password": "UniqueStrongPass!99",
                "password_confirm": "UniqueStrongPass!99",
                "is_staff": True,
                "is_superuser": True,
                "is_active": False,
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        created = User.objects.get(email="sneaky@example.com")
        self.assertFalse(created.is_staff)
        self.assertFalse(created.is_superuser)
        self.assertTrue(created.is_active)

    def test_registration_rejects_mismatched_and_weak_passwords(self) -> None:
        mismatch = self.client.post(
            reverse("v1:auth-register"),
            {
                "username": "mismatch",
                "email": "mismatch@example.com",
                "password": "UniqueStrongPass!99",
                "password_confirm": "DifferentPass!99",
            },
            format="json",
        )
        self.assertEqual(mismatch.status_code, status.HTTP_400_BAD_REQUEST)

        weak = self.client.post(
            reverse("v1:auth-register"),
            {
                "username": "weakuser",
                "email": "weak@example.com",
                "password": "password",
                "password_confirm": "password",
            },
            format="json",
        )
        self.assertEqual(weak.status_code, status.HTTP_400_BAD_REQUEST)

    def test_registration_throttling_returns_429(self) -> None:
        url = reverse("v1:auth-register")
        for idx in range(10):
            resp = self.client.post(
                url,
                {
                    "username": f"user{idx}",
                    "email": f"user{idx}@example.com",
                    "password": "password",
                    "password_confirm": "password",
                },
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        throttled = self.client.post(
            url,
            {
                "username": "user11",
                "email": "user11@example.com",
                "password": "UniqueStrongPass!99",
                "password_confirm": "UniqueStrongPass!99",
            },
            format="json",
        )
        self.assertEqual(throttled.status_code, status.HTTP_429_TOO_MANY_REQUESTS)


class CurrentUserAndPasswordChangeTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.password = "StrongPass123!"
        self.user = create_user(
            email="me@example.com",
            username="meuser",
            password=self.password,
        )

    def test_me_requires_authentication(self) -> None:
        response = self.client.get(reverse("v1:auth-me"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_me_get_and_patch_safe_fields_only(self) -> None:
        self.authenticate(self.user)
        url = reverse("v1:auth-me")

        get_resp = self.client.get(url)
        self.assertEqual(get_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(get_resp.data["email"], self.user.email)

        patch_resp = self.client.patch(
            url,
            {
                "first_name": "Updated",
                "preferences": {"genres": ["Sci-Fi"]},
                "is_staff": True,
                "is_superuser": True,
                "is_active": False,
                "email": "hacked@example.com",
            },
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, "Updated")
        self.assertEqual(self.user.preferences, {"genres": ["Sci-Fi"]})
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.user.email, "me@example.com")

    def test_password_change_updates_password_and_blacklists_refresh_tokens(self) -> None:
        login = self.client.post(
            reverse("v1:token_obtain_pair"),
            {"email": self.user.email, "password": self.password},
            format="json",
        )
        old_refresh = login.data["refresh"]
        self.authenticate(self.user)

        new_password = "BrandNewStrongPass!456"
        change_resp = self.client.post(
            reverse("v1:auth-password-change"),
            {
                "old_password": self.password,
                "new_password": new_password,
                "new_password_confirm": new_password,
            },
            format="json",
        )
        self.assertEqual(change_resp.status_code, status.HTTP_200_OK)

        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))

        # Previously issued refresh token must now be rejected.
        refresh_resp = self.client.post(
            reverse("v1:token_refresh"),
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_password_change_rejects_wrong_old_or_weak_new_password(self) -> None:
        self.authenticate(self.user)
        url = reverse("v1:auth-password-change")

        wrong_old = self.client.post(
            url,
            {
                "old_password": "WrongOldPassword!",
                "new_password": "BrandNewStrongPass!456",
                "new_password_confirm": "BrandNewStrongPass!456",
            },
            format="json",
        )
        self.assertEqual(wrong_old.status_code, status.HTTP_400_BAD_REQUEST)

        weak_new = self.client.post(
            url,
            {
                "old_password": self.password,
                "new_password": "password",
                "new_password_confirm": "password",
            },
            format="json",
        )
        self.assertEqual(weak_new.status_code, status.HTTP_400_BAD_REQUEST)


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
        response = self.client.get(reverse("v1:user-list"))
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_regular_user_list_returns_only_self(self) -> None:
        self.authenticate(self.user)
        response = self.client.get(reverse("v1:user-list"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["count"], 1)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(response.data["results"][0]["user_id"], str(self.user.user_id))

    def test_regular_user_can_retrieve_and_update_own_profile(self) -> None:
        self.authenticate(self.user)
        url = reverse("v1:user-detail", kwargs={"pk": self.user.user_id})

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
            reverse("v1:user-list"),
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
            reverse("v1:user-detail", kwargs={"pk": self.user.user_id})
        )
        self.assertEqual(own_resp.status_code, status.HTTP_403_FORBIDDEN)

        other_resp = self.client.delete(
            reverse("v1:user-detail", kwargs={"pk": self.other.user_id})
        )
        self.assertEqual(other_resp.status_code, status.HTTP_404_NOT_FOUND)

    def test_staff_can_list_create_update_and_delete_users(self) -> None:
        self.authenticate(self.staff)

        list_resp = self.client.get(reverse("v1:user-list"))
        self.assertEqual(list_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(list_resp.data["count"], 3)
        self.assertEqual(len(list_resp.data["results"]), 3)

        create_resp = self.client.post(
            reverse("v1:user-list"),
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
            reverse("v1:user-detail", kwargs={"pk": created_id}),
            {"last_name": "Chaplin"},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)

        delete_resp = self.client.delete(
            reverse("v1:user-detail", kwargs={"pk": created_id})
        )
        self.assertEqual(delete_resp.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(User.objects.filter(user_id=created_id).exists())

    def test_password_is_hashed_on_create_and_update(self) -> None:
        self.authenticate(self.staff)
        raw_initial = "InitialPass123!"
        create_resp = self.client.post(
            reverse("v1:user-list"),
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
            reverse("v1:user-detail", kwargs={"pk": created.user_id}),
            {"password": raw_updated},
            format="json",
        )
        self.assertEqual(patch_resp.status_code, status.HTTP_200_OK)
        created.refresh_from_db()
        self.assertNotEqual(created.password, raw_updated)
        self.assertTrue(created.check_password(raw_updated))

    def test_user_serializer_rejects_weak_password(self) -> None:
        self.authenticate(self.staff)
        response = self.client.post(
            reverse("v1:user-list"),
            {
                "username": "weakstaffuser",
                "email": "weakstaff@example.com",
                "password": "password",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_regular_user_cannot_modify_is_active(self) -> None:
        self.authenticate(self.user)
        response = self.client.patch(
            reverse("v1:user-detail", kwargs={"pk": self.user.user_id}),
            {"is_active": False, "is_staff": True, "is_superuser": True},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.user.refresh_from_db()
        self.assertTrue(self.user.is_active)
        self.assertFalse(self.user.is_staff)
        self.assertFalse(self.user.is_superuser)
