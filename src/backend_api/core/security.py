import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import bcrypt
import jwt

from backend_api.core.config import settings

ACCESS_TOKEN_TYPE = "access"
REFRESH_TOKEN_TYPE = "refresh"
_REGISTERED_CLAIMS = {"sub", "type", "iat", "nbf", "exp", "iss", "jti"}


def _password_digest(password: str) -> bytes:
    """Pre-hash so passwords longer than bcrypt's 72-byte limit keep full entropy."""
    return hashlib.sha256(password.encode("utf-8")).digest()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(
        _password_digest(password), bcrypt.gensalt(rounds=settings.BCRYPT_ROUNDS)
    ).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    if not plain or not hashed:
        return False
    try:
        return bcrypt.checkpw(_password_digest(plain), hashed.encode("utf-8"))
    except (TypeError, ValueError):
        return False


_REGISTERED_CLAIMS = {"sub", "type", "iat", "nbf", "exp", "iss", "jti", "aud"}


def _create_token(
    subject: str | int,
    expires_delta: timedelta,
    token_type: str,
    extra: dict[str, Any] | None = None,
) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(subject),
        "type": token_type,
        "iat": now,
        "nbf": now,
        "exp": now + expires_delta,
        "iss": settings.JWT_ISSUER,
        "aud": settings.JWT_AUDIENCE,
        "jti": uuid.uuid4().hex,
    }
    # Registered claims always win over caller-provided extras.
    if extra:
        payload.update({k: v for k, v in extra.items() if k not in _REGISTERED_CLAIMS})
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)


def create_access_token(subject: str | int, extra: dict[str, Any] | None = None) -> str:
    return _create_token(
        subject,
        timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        ACCESS_TOKEN_TYPE,
        extra,
    )


def create_refresh_token(subject: str | int, pwd_version: int = 0) -> str:
    return _create_token(
        subject,
        timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        REFRESH_TOKEN_TYPE,
        {"pwd_version": pwd_version},
    )


def decode_token(token: str, expected_type: str | None = None) -> dict[str, Any]:
    """Decode and validate a JWT. Raises `jwt.InvalidTokenError` on failure."""
    payload = jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
        issuer=settings.JWT_ISSUER,
        audience=settings.JWT_AUDIENCE,
        options={"require": ["exp", "iat", "sub", "type", "aud"]},
    )
    if expected_type and payload.get("type") != expected_type:
        raise jwt.InvalidTokenError(f"Expected a {expected_type} token")
    return payload


def token_blacklist_key(token: str) -> str:
    """Never store raw bearer tokens in Redis."""
    return f"bl:{hashlib.sha256(token.encode('utf-8')).hexdigest()}"
