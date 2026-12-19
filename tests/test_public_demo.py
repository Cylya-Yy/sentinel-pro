import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from web import Handler, _public_demo_enabled


class PublicDemoTests(unittest.TestCase):
    def test_public_demo_flag_is_enabled(self):
        with patch.dict(os.environ, {"SENTINEL_PUBLIC_DEMO": "true"}):
            self.assertTrue(_public_demo_enabled())

    def test_public_demo_allows_visitor_analysis_without_token(self):
        handler = SimpleNamespace(
            headers={},
            client_address=("203.0.113.8", 12345),
            _is_loopback=lambda: False,
        )
        with patch.dict(os.environ, {"SENTINEL_PUBLIC_DEMO": "true"}, clear=False):
            os.environ.pop("SENTINEL_API_TOKEN", None)
            self.assertTrue(Handler._authorized(handler, "api"))

    def test_public_demo_does_not_allow_admin_configuration(self):
        handler = SimpleNamespace(
            headers={},
            client_address=("203.0.113.8", 12345),
            _is_loopback=lambda: False,
        )
        with patch.dict(os.environ, {"SENTINEL_PUBLIC_DEMO": "true"}, clear=False):
            os.environ.pop("SENTINEL_ADMIN_TOKEN", None)
            self.assertFalse(Handler._authorized(handler, "admin"))


if __name__ == "__main__":
    unittest.main()
