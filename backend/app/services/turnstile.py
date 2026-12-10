"""Cloudflare Turnstile verification for public signup / partner apply."""

from __future__ import annotations

import logging
from typing import Any

import requests

from app.core.config import settings

logger = logging.getLogger(__name__)

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
MAX_TOKEN_LENGTH = 2048


class TurnstileError(Exception):
    """Raised when captcha is missing, invalid, or not configured in production."""


def turnstile_public_config() -> dict[str, Any]:
    """Public site key only — never expose the secret."""
    site_key = settings.turnstile_site_key.strip()
    secret = settings.turnstile_secret_key.strip()
    enabled = bool(site_key and secret)
    return {
        "enabled": enabled,
        "site_key": site_key if enabled else None,
    }


def turnstile_allowed_hostnames() -> set[str]:
    raw = (settings.turnstile_hostnames or "").strip()
    if not raw:
        return set()
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def extract_turnstile_token(payload: dict[str, Any] | None) -> str | None:
    """Accept JSON `turnstile_token` or form-style `cf-turnstile-response`."""
    if not payload:
        return None
    for key in ("turnstile_token", "cf-turnstile-response"):
        raw = payload.get(key)
        if isinstance(raw, str) and raw.strip():
            return raw.strip()
    return None


def ensure_turnstile_ok(
    token: str | None,
    *,
    remote_ip: str | None = None,
    expected_action: str | None = None,
) -> None:
    """Verify Turnstile token (Spin existing-widget / siteverify contract).

    - Secret configured → fail-closed: require token, siteverify success,
      matching action (when expected_action set), hostname in TURNSTILE_HOSTNAMES.
    - Secret missing + local/dev/test → safe bypass (logged).
    - Secret missing + production → reject.
    """
    secret = settings.turnstile_secret_key.strip()
    if not secret:
        if settings.is_local_env:
            logger.info("Turnstile bypass: secret not configured in local/dev env")
            return
        logger.error("Turnstile secret missing in non-local env; rejecting signup")
        raise TurnstileError("Captcha is not configured on the server.")

    cleaned = (token or "").strip()
    if not cleaned or len(cleaned) > MAX_TOKEN_LENGTH:
        raise TurnstileError("Captcha verification required.")

    allowed_hosts = turnstile_allowed_hostnames()
    if not allowed_hosts:
        if settings.is_local_env:
            logger.warning(
                "Turnstile: TURNSTILE_HOSTNAMES empty in local env; skipping hostname check"
            )
        else:
            logger.error("TURNSTILE_HOSTNAMES empty in non-local env; rejecting")
            raise TurnstileError("Captcha hostname allowlist is not configured.")

    payload: dict[str, str] = {
        "secret": secret,
        "response": cleaned,
    }
    if remote_ip:
        payload["remoteip"] = remote_ip

    try:
        response = requests.post(SITEVERIFY_URL, data=payload, timeout=10)
        if response.status_code >= 400:
            logger.warning("Turnstile siteverify HTTP %s", response.status_code)
            raise TurnstileError("Captcha verification temporarily unavailable.")
        data = response.json() if response.content else {}
    except TurnstileError:
        raise
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Turnstile siteverify request failed: %s", exc)
        raise TurnstileError("Captcha verification temporarily unavailable.") from exc

    if data.get("success") is not True:
        error_codes = data.get("error-codes") or data.get("error_codes") or []
        logger.warning("Turnstile verification failed: %s", error_codes)
        raise TurnstileError("Captcha verification failed. Refresh and try again.")

    if expected_action:
        returned_action = (data.get("action") or "").strip()
        if returned_action != expected_action:
            logger.warning(
                "Turnstile action mismatch: expected=%s got=%s",
                expected_action,
                returned_action or "<empty>",
            )
            raise TurnstileError("Captcha verification failed. Refresh and try again.")

    if allowed_hosts:
        hostname = (data.get("hostname") or "").strip().lower()
        if hostname not in allowed_hosts:
            logger.warning("Turnstile hostname rejected: %s", hostname or "<empty>")
            raise TurnstileError("Captcha verification failed. Refresh and try again.")
