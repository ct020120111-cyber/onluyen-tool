"""Password, Admin PIN, and session token hashing preserving v2.0.2 PBKDF2 compatibility.

Public interface:
- ``hash_password(password, salt_hex=None, iterations=120000) -> str``
- ``verify_password(password, stored) -> bool``
- ``needs_password_rehash(stored, target_iterations=210000) -> bool``
- ``hash_admin_pin(pin, iterations=120000) -> str``: salted PBKDF2 format.
- ``verify_admin_pin(pin, stored_hash) -> tuple[bool, str | None]``: validates new PBKDF2 OR legacy
  unsalted SHA-256 hex, returning an upgraded PBKDF2 hash when legacy PIN verifies.
- ``token_digest(token) -> str``
"""

from __future__ import annotations

import hashlib
import hmac
import os

LEGACY_PBKDF2_ITERATIONS = 120_000
MODERN_PBKDF2_ITERATIONS = 210_000


def hash_password(password: str, salt_hex: str | None = None, iterations: int = LEGACY_PBKDF2_ITERATIONS) -> str:
    """Hash a password using PBKDF2-HMAC-SHA256. Default returns legacy ``salt:dk`` format."""
    salt = bytes.fromhex(salt_hex) if salt_hex else os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, int(iterations))
    if int(iterations) == LEGACY_PBKDF2_ITERATIONS and salt_hex is None:
        return f"{salt.hex()}:{dk.hex()}"
    if salt_hex is not None and int(iterations) == LEGACY_PBKDF2_ITERATIONS:
        return f"{salt.hex()}:{dk.hex()}"
    return f"pbkdf2_sha256${int(iterations)}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: object) -> bool:
    """Verify both legacy ``salt:dk`` and versioned ``pbkdf2_sha256$iter$salt$dk`` hashes in constant time."""
    if not isinstance(password, str) or not stored:
        return False
    raw = str(stored).strip()
    try:
        if raw.startswith("pbkdf2_sha256$"):
            parts = raw.split("$", 3)
            if len(parts) != 4:
                return False
            iters = int(parts[1])
            salt = bytes.fromhex(parts[2])
            expected_dk = parts[3]
            dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters).hex()
            return hmac.compare_digest(dk, expected_dk)
        salt_hex, expected_dk = raw.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, LEGACY_PBKDF2_ITERATIONS).hex()
        return hmac.compare_digest(dk, expected_dk)
    except (ValueError, TypeError):
        return False


def needs_password_rehash(stored: object, target_iterations: int = MODERN_PBKDF2_ITERATIONS) -> bool:
    """Return True if stored password hash uses legacy format or fewer iterations than target."""
    raw = str(stored or "").strip()
    if not raw.startswith("pbkdf2_sha256$"):
        return True
    try:
        iters = int(raw.split("$", 3)[1])
        return iters < target_iterations
    except (ValueError, IndexError):
        return True


def hash_admin_pin(pin: str, iterations: int = LEGACY_PBKDF2_ITERATIONS) -> str:
    """Hash Admin PIN using salted PBKDF2-HMAC-SHA256."""
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, int(iterations))
    return f"pbkdf2_sha256${int(iterations)}${salt.hex()}${dk.hex()}"


def verify_admin_pin(pin: object, stored_hash: object) -> tuple[bool, str | None]:
    """Verify Admin PIN against salted PBKDF2 OR legacy unsalted SHA-256 hex digest.

    Returns ``(ok, upgraded_hash_or_none)``. When a legacy SHA-256 hash matches, the caller
    should persist ``upgraded_hash_or_none`` to upgrade security transparently.
    """
    expected = str(stored_hash or "").strip()
    if not expected or not isinstance(pin, str) or not pin:
        return False, None

    if expected.startswith("pbkdf2_sha256$"):
        return verify_password(pin, expected), None

    # Legacy v2.0.2 unsalted SHA-256 fallback (64-char hex)
    supplied = hashlib.sha256(pin.encode("utf-8")).hexdigest()
    if hmac.compare_digest(supplied, expected):
        return True, hash_admin_pin(pin)
    return False, None


def token_digest(token: object) -> str:
    """Return SHA-256 hex digest of a session token."""
    return hashlib.sha256(str(token or "").encode("utf-8")).hexdigest()
