"""Signup / partner-apply abuse filters for public registration endpoints.

Blocks automated vulnerability probes (SSTI, shell/RCE, SSRF out-of-band hosts)
and disposable/probe mailbox domains without relying on captcha.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Strict address: local@domain.tld — no quotes, spaces, braces, or shell metacharacters.
_EMAIL_RE = re.compile(
    r"^[a-z0-9](?:[a-z0-9._%+\-]{0,62}[a-z0-9])?@"
    r"(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}$",
    re.IGNORECASE,
)

_ATTACK_MARKERS = (
    "{{",
    "}}",
    "${",
    "$(",
    "`",
    "<script",
    "</",
    "IFS",
    "curl ",
    "wget ",
    "oast.",
    "interact.sh",
    "burpcollaborator",
    "\n",
    "\r",
    "\x00",
)

# Domains / suffixes seen in this flood and common OOB probe hosts.
_BLOCKED_EMAIL_DOMAINS = frozenset(
    {
        "euploading.com",
        "oast.site",
        "oast.fun",
        "oast.live",
        "oast.me",
        "oast.pro",
        "oastify.com",
        "interact.sh",
        "burpcollaborator.net",
        "requestbin.net",
        "pipedream.net",
        "webhook.site",
        "mailinator.com",
        "guerrillamail.com",
        "guerrillamail.net",
        "sharklasers.com",
        "tempmail.com",
        "temp-mail.org",
        "10minutemail.com",
        "yopmail.com",
        "trashmail.com",
        "discard.email",
        "mailnull.com",
    }
)

_BLOCKED_DOMAIN_SUFFIXES = (
    ".oast.site",
    ".oast.fun",
    ".oast.live",
    ".oast.me",
    ".oast.pro",
    ".oastify.com",
    ".interact.sh",
    ".burpcollaborator.net",
)

# BurstCo-* and serial “i22190 Co” / “i24099co” style names from the Dec 2026 flood.
# Intentionally does not ban short human names like "Acme Co".
_PROBE_PROJECT_RE = re.compile(
    r"^(?:burstco(?:[-_]?[a-z0-9]+)?|[di]?\d{4,6}\s*co)$",
    re.IGNORECASE,
)

_SAFE_NOTIFY_RE = re.compile(r"[^a-zA-Z0-9@._+\-/: ]+")


@dataclass(frozen=True)
class SignupValidationError(ValueError):
    """Raised when a public signup field fails abuse checks."""

    message: str

    def __str__(self) -> str:  # pragma: no cover - dataclass convenience
        return self.message


def normalize_email(value: str) -> str:
    return (value or "").strip().lower()


def email_domain(email: str) -> str:
    normalized = normalize_email(email)
    if "@" not in normalized:
        return ""
    return normalized.rsplit("@", 1)[-1]


def is_blocked_email_domain(domain: str) -> bool:
    host = (domain or "").strip().lower().rstrip(".")
    if not host:
        return False
    if host in _BLOCKED_EMAIL_DOMAINS:
        return True
    return any(host.endswith(suffix) for suffix in _BLOCKED_DOMAIN_SUFFIXES)


def contains_attack_payload(value: str, *, disallow_whitespace: bool = False) -> bool:
    text = value or ""
    lowered = text.lower()
    if any(marker.lower() in lowered for marker in _ATTACK_MARKERS):
        return True
    # Quoted local-parts / unbalanced quotes are a common fuzzing vector.
    if '"' in text or "'" in text:
        return True
    if disallow_whitespace and (" " in text or "\t" in text):
        return True
    return False


def is_strict_email(email: str) -> bool:
    normalized = normalize_email(email)
    if not normalized or len(normalized) > 254:
        return False
    if contains_attack_payload(normalized, disallow_whitespace=True):
        return False
    if not _EMAIL_RE.fullmatch(normalized):
        return False
    domain = email_domain(normalized)
    if is_blocked_email_domain(domain):
        return False
    # Reject numeric-only / empty labels already covered by regex; also reject IP literals.
    if domain.startswith("[") or re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", domain):
        return False
    return True


def validate_public_email(email: str, *, field_name: str = "email") -> str:
    normalized = normalize_email(email)
    if not is_strict_email(normalized):
        raise SignupValidationError(f"Enter a valid {field_name}.")
    return normalized


def validate_public_text_field(
    value: str,
    *,
    field_name: str,
    min_length: int = 2,
    max_length: int = 255,
    allow_empty: bool = False,
) -> str:
    text = (value or "").strip()
    if not text:
        if allow_empty:
            return ""
        raise SignupValidationError(f"Fill in required field: {field_name}.")
    if len(text) < min_length:
        raise SignupValidationError(f"{field_name} is too short.")
    if len(text) > max_length:
        raise SignupValidationError(f"{field_name} is too long.")
    if contains_attack_payload(text):
        raise SignupValidationError(f"Invalid characters in {field_name}.")
    return text


def looks_like_probe_project_name(name: str) -> bool:
    compact = re.sub(r"\s+", " ", (name or "").strip())
    return bool(_PROBE_PROJECT_RE.fullmatch(compact))


def validate_company_name(name: str) -> str:
    cleaned = validate_public_text_field(name, field_name="company_name", min_length=2, max_length=255)
    if looks_like_probe_project_name(cleaned):
        raise SignupValidationError("Company name looks automated. Use your real project name.")
    return cleaned


def honeypot_triggered(payload: dict) -> bool:
    """True when a hidden bot-only field was filled."""
    for key in ("website", "company_url", "homepage", "fax", "hp_field"):
        raw = payload.get(key)
        if raw is None:
            continue
        if isinstance(raw, str) and raw.strip():
            return True
        if not isinstance(raw, str) and raw:
            return True
    return False


def safe_notify_fragment(value: str, *, max_length: int = 120) -> str:
    """Strip attack characters before echoing user input into Telegram/email ops lines."""
    text = (value or "").strip()
    if not text:
        return "—"
    if contains_attack_payload(text) or looks_like_probe_project_name(text):
        return "[redacted]"
    cleaned = _SAFE_NOTIFY_RE.sub("", text)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return "[redacted]"
    if len(cleaned) > max_length:
        return cleaned[: max_length - 1] + "…"
    return cleaned
