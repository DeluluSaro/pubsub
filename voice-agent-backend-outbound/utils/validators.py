"""Input validation helpers shared across the API and CSV import."""

import re

# E.164-ish: optional +, 8–15 digits. Twilio requires E.164 for `to`/`from`.
_E164_RE = re.compile(r"^\+?[1-9]\d{7,14}$")


def normalize_phone(raw: str) -> str | None:
    """Return an E.164 phone number, or None if it can't be made valid.

    Strips spaces, dashes, parentheses. A leading '+' is preserved; otherwise
    the caller is responsible for having included a country code.
    """
    if not raw:
        return None
    cleaned = re.sub(r"[\s\-()]", "", raw.strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    digits = cleaned[1:] if cleaned.startswith("+") else cleaned
    if not digits.isdigit():
        return None
    candidate = "+" + digits if not cleaned.startswith("+") else cleaned
    return candidate if _E164_RE.match(candidate) else None


def is_valid_phone(raw: str) -> bool:
    return normalize_phone(raw) is not None


def is_valid_account_sid(sid: str) -> bool:
    """Twilio Account SIDs start with 'AC' followed by 32 hex chars."""
    return bool(sid) and bool(re.fullmatch(r"AC[0-9a-fA-F]{32}", sid))
