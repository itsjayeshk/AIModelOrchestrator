"""Encryption of stored provider keys (Fernet: AES-128-CBC + HMAC-SHA256, authenticated)."""
from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import Settings
from app.core.logging import get_logger

log = get_logger("crypto")


class DecryptionError(Exception):
    """The stored value cannot be decrypted (wrong or changed APP_ENCRYPTION_KEY)."""


class SecretBox:
    def __init__(self, key: bytes):
        self._f = Fernet(key)

    def encrypt(self, plaintext: str) -> str:
        return self._f.encrypt(plaintext.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return self._f.decrypt(token.encode()).decode()
        except InvalidToken as e:
            raise DecryptionError("Stored key cannot be decrypted with the current encryption key") from e


_BOX: SecretBox | None = None
_BOX_ID: tuple | None = None


def get_secret_box(s: Settings) -> SecretBox:
    """Key from APP_ENCRYPTION_KEY; otherwise a key file in data_dir (created once, mode 0600)."""
    global _BOX, _BOX_ID
    ident = (s.app_encryption_key.get_secret_value() if s.app_encryption_key else None, s.data_dir)
    if _BOX is not None and ident == _BOX_ID:
        return _BOX
    if s.app_encryption_key:
        key = s.app_encryption_key.get_secret_value().encode()
    else:
        path = Path(s.data_dir) / "secret.key"
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists():
            key = path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(key)
            log.warning("encryption_key_generated", path=str(path),
                        hint="Set APP_ENCRYPTION_KEY and back it up; losing it makes stored keys unreadable")
    try:
        _BOX = SecretBox(key)
    except (ValueError, TypeError) as e:
        raise RuntimeError("APP_ENCRYPTION_KEY is not a valid Fernet key. Generate one with: "
                           "python -c \"from cryptography.fernet import Fernet; "
                           "print(Fernet.generate_key().decode())\"") from e
    _BOX_ID = ident
    return _BOX
