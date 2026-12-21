"""Password hashing (scrypt) and symmetric Fernet encryption for stored OAuth/IMAP credentials."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return f"scrypt${salt.hex()}${key.hex()}"


def verify_password(password: str, hashed: str) -> bool:
    try:
        scheme, salt_hex, key_hex = hashed.split("$")
        if scheme != "scrypt":
            return False
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(key_hex)
        key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
        return hmac.compare_digest(key, expected)
    except Exception:
        return False


class CredentialVault:
    """Encrypts sensitive mail provider tokens/passwords before storing in DB."""

    def __init__(self, data_dir: Path, configured_key: str | None = None) -> None:
        if configured_key:
            key = configured_key.strip().encode("utf-8")
        else:
            data_dir.mkdir(parents=True, exist_ok=True)
            key_file = data_dir / ".secret.key"
            if key_file.is_file():
                key = key_file.read_bytes().strip()
            else:
                key = Fernet.generate_key()
                key_file.write_bytes(key)
        self._fernet = Fernet(key)

    def encrypt_dict(self, payload: dict[str, Any]) -> str:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        return self._fernet.encrypt(raw).decode("utf-8")

    def decrypt_dict(self, token: str | None) -> dict[str, Any]:
        if not token:
            return {}
        raw = self._fernet.decrypt(token.encode("utf-8"))
        return json.loads(raw.decode("utf-8"))
