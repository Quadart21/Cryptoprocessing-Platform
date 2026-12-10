"""Cloudflare Turnstile verification for public signup / partner apply."""

from __future__ import annotations

import logging
from typing import Any

import requests

from app.core.config import settings

logger = logging.getLogger(__name__)

SITEVERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"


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


def ensure_turnstile_ok(token: str | None, *, remote_ip: str | None = None) -> None:
    """Verify Turnstile token.

    - Secret configured → fail-closed (token required + Cloudflare siteverify).
    - Secret missing + local/dev/test → safe bypass (logged).
    - Secret missing + production → reject (do not leave signup open without captcha).
    """
    secret = settings.turnstile_secret_key.strip()
    if not secret:
        if settings.is_local_env:
            logger.info("Turnstile bypass: secret not configured in local/dev env")
            return
        logger.error("Turnstile secret missing in non-local env; rejecting signup")
        raise TurnstileError("Captcha is not configured on the server.")

    cleaned = (token or "").strip()
    if not cleaned:
        raise TurnstileError("Captcha verification required.")

    payload: dict[str, str] = {
        "secret": secret,
        "response": cleaned,
    }
    if remote_ip:
        payload["remoteip"] = remote_ip

    try:
        response = requests.post(SITEVERIFY_URL, data=payload, timeout=10)
        data = response.json() if response.content else {}
    except (requests.RequestException, ValueError) as exc:
        logger.warning("Turnstile siteverify request failed: %s", exc)
        raise TurnstileError("Captcha verification temporarily unavailable.") from exc

    if not data.get("success"):
        error_codes = data.get("error-codes") or data.get("error_codes") or []
        logger.warning("Turnstile verification failed: %s", error_codes)
        raise TurnstileError("Captcha verification failed. Refresh and try again.")
