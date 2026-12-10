from __future__ import annotations

import unittest
from unittest.mock import MagicMock, patch

from app.core.config import settings
from app.services.turnstile import TurnstileError, ensure_turnstile_ok, turnstile_public_config


class TurnstileServiceTests(unittest.TestCase):
    def test_public_config_disabled_without_keys(self) -> None:
        with patch.object(settings, "turnstile_site_key", ""), patch.object(
            settings, "turnstile_secret_key", ""
        ):
            cfg = turnstile_public_config()
        self.assertFalse(cfg["enabled"])
        self.assertIsNone(cfg["site_key"])

    def test_public_config_enabled_with_both_keys(self) -> None:
        with patch.object(settings, "turnstile_site_key", "site-public"), patch.object(
            settings, "turnstile_secret_key", "secret-private"
        ):
            cfg = turnstile_public_config()
        self.assertTrue(cfg["enabled"])
        self.assertEqual(cfg["site_key"], "site-public")

    def test_local_bypass_without_secret(self) -> None:
        with patch.object(settings, "turnstile_secret_key", ""), patch.object(
            settings, "app_env", "local"
        ):
            ensure_turnstile_ok(None)

    def test_production_rejects_without_secret(self) -> None:
        with patch.object(settings, "turnstile_secret_key", ""), patch.object(
            settings, "app_env", "production"
        ):
            with self.assertRaises(TurnstileError):
                ensure_turnstile_ok("token")

    def test_configured_requires_token(self) -> None:
        with patch.object(settings, "turnstile_secret_key", "secret"):
            with self.assertRaises(TurnstileError):
                ensure_turnstile_ok("")

    def test_configured_verifies_with_cloudflare(self) -> None:
        mock_response = MagicMock()
        mock_response.content = b'{"success":true}'
        mock_response.json.return_value = {"success": True}
        with patch.object(settings, "turnstile_secret_key", "secret"), patch(
            "app.services.turnstile.requests.post", return_value=mock_response
        ) as post:
            ensure_turnstile_ok("tok", remote_ip="1.2.3.4")
        post.assert_called_once()
        kwargs = post.call_args.kwargs
        self.assertEqual(kwargs["data"]["secret"], "secret")
        self.assertEqual(kwargs["data"]["response"], "tok")
        self.assertEqual(kwargs["data"]["remoteip"], "1.2.3.4")

    def test_configured_rejects_failed_verify(self) -> None:
        mock_response = MagicMock()
        mock_response.content = b'{"success":false}'
        mock_response.json.return_value = {"success": False, "error-codes": ["invalid-input-response"]}
        with patch.object(settings, "turnstile_secret_key", "secret"), patch(
            "app.services.turnstile.requests.post", return_value=mock_response
        ):
            with self.assertRaises(TurnstileError):
                ensure_turnstile_ok("bad")


if __name__ == "__main__":
    unittest.main()
