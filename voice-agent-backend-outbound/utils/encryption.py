"""Fernet symmetric encryption for Twilio auth tokens.

Tokens are encrypted before they ever hit the database and decrypted only at the
moment a Twilio client is constructed. Plaintext tokens are never logged.

Generate a key once and put it in ENCRYPTION_KEY:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken

from config import settings


class EncryptionError(RuntimeError):
    """Raised when encryption/decryption fails (bad key or corrupt ciphertext)."""


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    if not settings.ENCRYPTION_KEY:
        raise EncryptionError("ENCRYPTION_KEY is not configured")
    try:
        return Fernet(settings.ENCRYPTION_KEY.encode())
    except (ValueError, TypeError) as exc:
        raise EncryptionError(f"ENCRYPTION_KEY is not a valid Fernet key: {exc}") from exc


def encrypt(plaintext: str) -> str:
    """Encrypt a string, returning URL-safe base64 ciphertext."""
    if plaintext is None:
        raise EncryptionError("Cannot encrypt None")
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt(ciphertext: str) -> str:
    """Decrypt ciphertext produced by `encrypt`. Raises EncryptionError on failure."""
    try:
        return _fernet().decrypt(ciphertext.encode()).decode()
    except InvalidToken as exc:
        raise EncryptionError("Failed to decrypt token (wrong key or corrupt data)") from exc
