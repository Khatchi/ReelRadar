import importlib
import os
import unittest
from unittest.mock import patch

from django.test import SimpleTestCase


class SettingsConfigTests(SimpleTestCase):
    @unittest.expectedFailure
    def test_debug_false_string_parses_as_boolean_false(self) -> None:
        # Finding H3 (fixed in Stage 3): settings.py uses env('DEBUG') instead of env.bool('DEBUG'),
        # so DEBUG="False" evaluates as the truthy string "False".
        import movie_recommendation.settings as project_settings

        try:
            with patch.dict(os.environ, {"DEBUG": "False"}):
                importlib.reload(project_settings)
                self.assertIs(project_settings.DEBUG, False)
        finally:
            importlib.reload(project_settings)
