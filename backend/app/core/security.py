"""Password hashing and bearer-token primitives.

No authentication framework: passwords use bcrypt, tokens are random
``secrets`` values stored only as SHA-256 hashes.
"""

import hashlib
import secrets

import bcrypt

# 32 bytes of CSPRNG entropy; URL-safe so it fits a Authorization header.
TOKEN_BYTES = 32

# Lazily computed bcrypt hash used to equalize login timing for unknown
# emails (see verify_password).
_dummy_hash: str | None = None


def hash_password(plain: str) -> str:
    """Hash a password with bcrypt (salt included in the digest)."""
    return bcrypt.hashpw(plain.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain: str, hashed: str | None) -> bool:
    """Check a password against a bcrypt hash.

    When ``hashed`` is None (unknown user or password-less eval account), a
    comparison against a dummy hash is still performed so that failed logins
    take the same time whether or not the email exists. The dummy hash is
    random per process and never matches a real credential.
    """
    global _dummy_hash
    if hashed is None:
        if _dummy_hash is None:
            _dummy_hash = hash_password(secrets.token_urlsafe(16))
        hashed = _dummy_hash
    try:
        return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def generate_token() -> str:
    """Create a cryptographically secure opaque bearer token."""
    return secrets.token_urlsafe(TOKEN_BYTES)


def hash_token(raw: str) -> str:
    """Deterministic hash used to look up a token in the database.

    The raw token is never stored; SHA-256 is safe here because tokens carry
    256 bits of randomness (not guessable, so not brute-forceable).
    """
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
