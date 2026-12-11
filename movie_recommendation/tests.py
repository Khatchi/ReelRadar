import importlib
import os
from unittest.mock import patch

from django.test import SimpleTestCase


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
