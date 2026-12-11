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

# Domains / suffixes seen in floods and common disposable / OOB probe hosts.
_BLOCKED_EMAIL_DOMAINS = frozenset(
    {
        # Dec 2026 waves
        "euploading.com",
        "mail2me.co",
        # OOB / collaborator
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
        # Disposable / throwaway mailboxes
        "mailinator.com",
        "guerrillamail.com",
        "guerrillamail.net",
        "sharklasers.com",
        "tempmail.com",
        "temp-mail.org",
        "tempmailo.com",
        "10minutemail.com",
        "yopmail.com",
        "trashmail.com",
        "discard.email",
        "mailnull.com",
        "getnada.com",
        "nada.ltd",
        "emailondeck.com",
        "fakeinbox.com",
        "mailcatch.com",
        "maildrop.cc",
        "mailnesia.com",
        "moakt.com",
        "throwawaymail.com",
        "trash-mail.com",
        "tmpmail.org",
        "tmpmail.net",
        "tmpeml.com",
        "guerrilla.email",
        "grr.la",
        "spamgourmet.com",
        "mail-temp.com",
        "tempail.com",
        "tempr.email",
        "discardmail.com",
        "dispostable.com",
        "mailsac.com",
        "inboxkitten.com",
        "burnermail.io",
        "guerrillamailblock.com",
        "spam4.me",
        "mailtemp.net",
        "mytemp.email",
        "tempinbox.com",
        "tempmail.dev",
        "emailfake.com",
        "crazymailing.com",
        "dropmail.me",
        "mailforspam.com",
        "mintemail.com",
        "mailpoof.com",
        "temp-mail.io",
        "1secmail.com",
        "1secmail.org",
        "1secmail.net",
        "softs.ltd",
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
    ".mail2me.co",
)

# BurstCo-* and serial “i22190 Co” / “i24099co” style names from the Dec 2026 flood.
# Intentionally does not ban short human names like "Acme Co".
_PROBE_PROJECT_RE = re.compile(
    r"^(?:burstco(?:[-_]?[a-z0-9]+)?|[di]?\d{4,6}\s*co)$",
    re.IGNORECASE,
)

# Cycling fake merchant brands from the 11 Dec 2026 mail2me.co wave.
_SPAM_PROJECT_NAMES = frozenset(
    {
        "beacon hill bakery",
        "harborline freight",
        "cedar stone landscaping",
        "lakeshore dental group",
        "ironwood coffee roasters",
        "fairview auto works",
    }
)

# Random throwaway locals like p0m0feh1kuf2 (alphanumeric, digits interleaved).
_THROWAWAY_LOCAL_RE = re.compile(r"^[a-z0-9]{10,32}$")
_SIMPLE_NAME_YEAR_RE = re.compile(r"^[a-z]{2,20}\d{2,4}$")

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


def email_local_part(email: str) -> str:
    normalized = normalize_email(email)
    if "@" not in normalized:
        return ""
    return normalized.rsplit("@", 1)[0]


def looks_like_throwaway_mailbox_local(local: str) -> bool:
    """True for bot-style locals: long alnum soup with interleaved digits (p0m0feh1kuf2)."""
    text = (local or "").strip().lower()
    if not _THROWAWAY_LOCAL_RE.fullmatch(text):
        return False
    if _SIMPLE_NAME_YEAR_RE.fullmatch(text):
        return False
    has_letter = any(c.isalpha() for c in text)
    has_digit = any(c.isdigit() for c in text)
    if not (has_letter and has_digit):
        return False
    digit_count = sum(1 for c in text if c.isdigit())
    if digit_count < 2:
        return False
    # Require digit/letter transitions (random soup), not trailing digits only.
    transitions = sum(
        1
        for left, right in zip(text, text[1:])
        if left.isalpha() != right.isalpha()
    )
    return transitions >= 3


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
    if looks_like_throwaway_mailbox_local(email_local_part(normalized)):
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


def normalize_company_key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def looks_like_probe_project_name(name: str) -> bool:
    compact = re.sub(r"\s+", " ", (name or "").strip())
    if bool(_PROBE_PROJECT_RE.fullmatch(compact)):
        return True
    return normalize_company_key(compact) in _SPAM_PROJECT_NAMES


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
