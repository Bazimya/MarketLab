"""Password check for the dashboard.

Only a salted PBKDF2-SHA256 HASH of the password is stored, in the MARKETLAB_UI_PASSWORD_HASH setting
(the project's .env file locally, or the server's environment). The password itself is never stored,
logged or committed. Create the hash with:   python -m marketlab ui-password

Format:  pbkdf2_sha256$<iterations>$<salt, base64>$<hash, base64>
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from pathlib import Path
from typing import Optional

ENV_VAR = "MARKETLAB_UI_PASSWORD_HASH"
ITERATIONS = 600_000
MIN_PASSWORD_LENGTH = 12


class PasswordError(ValueError):
    """The password or the stored hash is unusable."""


def hash_password(password: str, iterations: int = ITERATIONS, salt: Optional[bytes] = None) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise PasswordError(f"use at least {MIN_PASSWORD_LENGTH} characters")
    salt = salt if salt is not None else os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "$".join(["pbkdf2_sha256", str(iterations), base64.b64encode(salt).decode(), base64.b64encode(digest).decode()])


def verify_password(password: str, stored: str) -> bool:
    """True only if `password` matches the stored hash. A malformed hash never matches."""
    try:
        scheme, iterations, salt_b64, digest_b64 = stored.split("$")
        if scheme != "pbkdf2_sha256":
            return False
        salt, expected = base64.b64decode(salt_b64, validate=True), base64.b64decode(digest_b64, validate=True)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def configured_hash() -> Optional[str]:
    value = os.environ.get(ENV_VAR, "").strip()
    return value or None


def write_hash_to_env_file(env_path: Path, password_hash: str) -> None:
    """Set MARKETLAB_UI_PASSWORD_HASH in a .env file, keeping every other line as it is."""
    lines = env_path.read_text(encoding="utf-8").splitlines() if env_path.exists() else []
    lines = [line for line in lines if not line.startswith(f"{ENV_VAR}=")]
    lines.append(f"{ENV_VAR}='{password_hash}'")
    env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(env_path, 0o600)  # readable by the owner only
