import importlib
import os
from unittest.mock import patch

from django.test import SimpleTestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.exceptions import APIException

from movie_recommendation.exceptions import custom_exception_handler
from movie_recommendation.testing import BaseAPITestCase, create_movie, create_user
from movies.tmdb import TMDbError


class _ConflictException(APIException):
    status_code = status.HTTP_409_CONFLICT
    default_detail = "Resource conflict."
    default_code = "conflict"


class SettingsConfigTests(SimpleTestCase):
    def test_debug_false_string_parses_as_boolean_false(self) -> None:
        import movie_recommendation.settings as project_settings

        try:
            with patch.dict(os.environ, {"DEBUG": "False"}):
                importlib.reload(project_settings)
                self.assertIs(project_settings.DEBUG, False)
        finally:
            importlib.reload(project_settings)

    def test_token_authentication_removed_from_defaults(self) -> None:
        from django.conf import settings

        auth_classes = settings.REST_FRAMEWORK["DEFAULT_AUTHENTICATION_CLASSES"]
        self.assertNotIn(
            "rest_framework.authentication.TokenAuthentication",
            auth_classes,
        )

    def test_redis_url_switches_caches_to_redis_and_falls_back_to_locmem(self) -> None:
        import movie_recommendation.settings as project_settings

        try:
            with patch.dict(os.environ, {"REDIS_URL": "redis://redis:6379/1"}):
                importlib.reload(project_settings)
                cfg = project_settings.CACHES["default"]
                self.assertEqual(
                    cfg["BACKEND"],
                    "django.core.cache.backends.redis.RedisCache",
                )
                self.assertEqual(cfg["LOCATION"], "redis://redis:6379/1")
                self.assertEqual(cfg["KEY_PREFIX"], "reelradar")
                self.assertEqual(cfg["OPTIONS"]["socket_timeout"], 2)

            with patch.dict(os.environ, {"REDIS_URL": ""}):
                importlib.reload(project_settings)
                self.assertEqual(
                    project_settings.CACHES["default"]["BACKEND"],
                    "django.core.cache.backends.locmem.LocMemCache",
                )
        finally:
            importlib.reload(project_settings)


class VersioningAndErrorFormatTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create_user(email="err@example.com", username="erruser")
        create_movie(tmdb_id=550, title="Fight Club", release_year=1999)

    def _assert_error_envelope(self, data: dict) -> dict:
        self.assertIn("error", data)
        err = data["error"]
        self.assertEqual(set(err.keys()), {"code", "message", "details"})
        self.assertIsInstance(err["code"], str)
        self.assertIsInstance(err["message"], str)
        return err

    def test_versioned_v1_paths_and_removed_unversioned_paths(self) -> None:
        self.assertEqual(reverse("v1:movie-list"), "/api/v1/movies/")
        self.assertEqual(reverse("v1:rating-list"), "/api/v1/ratings/")
        self.assertEqual(reverse("v1:watchlist-list"), "/api/v1/watchlist/")
        self.assertEqual(reverse("v1:recommendation-list"), "/api/v1/recommendations/")
        self.assertEqual(reverse("v1:user-list"), "/api/v1/users/")
        self.assertEqual(reverse("v1:auth-register"), "/api/v1/auth/register/")
        self.assertEqual(reverse("v1:token_obtain_pair"), "/api/v1/token/")
        self.assertEqual(reverse("v1:token_refresh"), "/api/v1/token/refresh/")

        self.assertEqual(self.client.get("/api/movies/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self.client.get("/api/token/").status_code, status.HTTP_404_NOT_FOUND)

    def test_error_format_400_validation_preserves_field_details(self) -> None:
        self.authenticate(self.user)
        resp = self.client.post(
            reverse("v1:rating-list"),
            {"tmdb_id": 550, "rating": 99},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)
        err = self._assert_error_envelope(resp.data)
        self.assertEqual(err["code"], "validation_error")
        self.assertIn("rating", err["details"])

    def test_error_format_401_unauthorized(self) -> None:
        resp = self.client.get(reverse("v1:rating-list"))
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)
        self._assert_error_envelope(resp.data)

    def test_error_format_403_forbidden(self) -> None:
        self.authenticate(self.user)
        resp = self.client.delete(
            reverse("v1:user-detail", kwargs={"pk": self.user.user_id})
        )
        self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN)
        self._assert_error_envelope(resp.data)

    def test_error_format_404_not_found(self) -> None:
        resp = self.client.get(
            reverse("v1:movie-detail", kwargs={"tmdb_id": "not-an-int"})
        )
        self.assertEqual(resp.status_code, status.HTTP_404_NOT_FOUND)
        err = self._assert_error_envelope(resp.data)
        self.assertEqual(err["code"], "not_found")

    def test_error_format_405_method_not_allowed(self) -> None:
        self.authenticate(self.user)
        resp = self.client.put(reverse("v1:auth-me"), {}, format="json")
        self.assertEqual(resp.status_code, status.HTTP_405_METHOD_NOT_ALLOWED)
        self._assert_error_envelope(resp.data)

    def test_error_format_409_conflict_via_handler(self) -> None:
        resp = custom_exception_handler(_ConflictException(), {})
        self.assertEqual(resp.status_code, status.HTTP_409_CONFLICT)
        err = self._assert_error_envelope(resp.data)
        self.assertEqual(err["code"], "conflict")

    def test_error_format_429_throttled(self) -> None:
        url = reverse("v1:token_obtain_pair")
        for _ in range(10):
            self.client.post(
                url,
                {"email": self.user.email, "password": "wrong"},
                format="json",
            )
        resp = self.client.post(
            url,
            {"email": self.user.email, "password": "wrong"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        err = self._assert_error_envelope(resp.data)
        self.assertEqual(err["code"], "throttled")

    @patch("movies.services.TMDbAPI.get_movie_details")
    def test_error_format_503_service_unavailable(self, mock_details) -> None:
        mock_details.side_effect = TMDbError("upstream secret")
        resp = self.client.get(reverse("v1:movie-detail", kwargs={"tmdb_id": 999999}))
        self.assertEqual(resp.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        err = self._assert_error_envelope(resp.data)
        self.assertEqual(err["code"], "service_unavailable")
        self.assertNotIn("upstream secret", str(resp.data))

    def test_error_format_500_unexpected_exception_hides_internals(self) -> None:
        with patch("movie_recommendation.exceptions.logger.exception") as mock_log:
            resp = custom_exception_handler(RuntimeError("db password leak"), {})

        self.assertEqual(resp.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        err = self._assert_error_envelope(resp.data)
        self.assertEqual(err["code"], "internal_server_error")
        self.assertIsNone(err["details"])
        self.assertNotIn("db password leak", str(resp.data))
        mock_log.assert_called_once()


class HealthAndDocsTests(BaseAPITestCase):
    def setUp(self) -> None:
        super().setUp()
        self.user = create_user(email="docsuser@example.com", username="docsuser")
        self.staff = create_user(
            email="docsstaff@example.com",
            username="docsstaff",
            is_staff=True,
        )

    def test_health_returns_200_when_database_is_reachable(self) -> None:
        response = self.client.get(reverse("health-check"))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(
            response.data,
            {"status": "ok", "database": "ok", "cache": "ok"},
        )

    @patch("movie_recommendation.health.connection.cursor")
    def test_health_returns_503_when_database_is_unavailable(self, mock_cursor) -> None:
        from django.db import OperationalError

        mock_cursor.side_effect = OperationalError("postgres host=10.0.0.5 password=secret")

        response = self.client.get(reverse("health-check"))

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(
            response.data,
            {"status": "error", "database": "unavailable", "cache": "ok"},
        )
        self.assertNotIn("password=secret", str(response.data))

    @patch("movie_recommendation.health.cache.set")
    def test_health_returns_503_when_cache_is_unavailable(self, mock_cache_set) -> None:
        mock_cache_set.side_effect = ConnectionError("redis://:supersecret@redis:6379/1 refused")

        response = self.client.get(reverse("health-check"))

        self.assertEqual(response.status_code, status.HTTP_503_SERVICE_UNAVAILABLE)
        self.assertEqual(
            response.data,
            {"status": "error", "database": "ok", "cache": "unavailable"},
        )
        self.assertNotIn("supersecret", str(response.data))

    def test_docs_access_policy_under_debug_true_and_false(self) -> None:
        from django.test import override_settings

        doc_urls = [
            reverse("schema"),
            reverse("schema-swagger-ui"),
            reverse("schema-redoc"),
        ]

        with override_settings(DEBUG=True):
            for url in doc_urls:
                self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)

        with override_settings(DEBUG=False):
            for url in doc_urls:
                self.assertEqual(
                    self.client.get(url).status_code,
                    status.HTTP_401_UNAUTHORIZED,
                )

            self.authenticate(self.user)
            for url in doc_urls:
                self.assertEqual(
                    self.client.get(url).status_code,
                    status.HTTP_403_FORBIDDEN,
                )

            self.authenticate(self.staff)
            for url in doc_urls:
                self.assertEqual(self.client.get(url).status_code, status.HTTP_200_OK)

    def test_openapi_schema_has_valid_summaries_tags_and_bearer_security(self) -> None:
        from drf_spectacular.generators import SchemaGenerator

        schema = SchemaGenerator().get_schema(request=None, public=True)
        self.assertIsNotNone(schema)
        self.assertIn("paths", schema)
        self.assertTrue(len(schema["paths"]) > 0)

        security_schemes = schema.get("components", {}).get("securitySchemes", {})
        bearer_schemes = [
            scheme
            for scheme in security_schemes.values()
            if scheme.get("type") == "http" and scheme.get("scheme") == "bearer"
        ]
        self.assertTrue(bearer_schemes, "Expected a Bearer JWT security scheme in OpenAPI schema")

        http_methods = {"get", "post", "put", "patch", "delete"}
        for path_str, path_item in schema["paths"].items():
            for method, operation in path_item.items():
                if method not in http_methods:
                    continue
                summary = operation.get("summary", "")
                self.assertTrue(
                    0 < len(summary) < 60,
                    f"{method.upper()} {path_str} invalid summary ({len(summary)}): {summary!r}",
                )
                tags = operation.get("tags", [])
                self.assertTrue(
                    len(tags) >= 1,
                    f"{method.upper()} {path_str} missing tags",
                )
