from datetime import UTC, datetime, timedelta

import jwt
import pytest

from backend_api.core.config import settings
from backend_api.core.security import (
    ACCESS_TOKEN_TYPE,
    REFRESH_TOKEN_TYPE,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    token_blacklist_key,
    verify_password,
)


def test_password_hash_roundtrip():
    hashed = hash_password("Password123!")
    assert hashed != "Password123!"
    assert verify_password("Password123!", hashed)
    assert not verify_password("wrong", hashed)


def test_passwords_longer_than_bcrypt_limit_are_supported():
    password = "a" * 200
    hashed = hash_password(password)
    assert verify_password(password, hashed)
    assert not verify_password("a" * 199 + "b", hashed)


def test_invalid_hash_does_not_raise():
    assert verify_password("Password123!", "not-a-hash") is False


def test_access_and_refresh_tokens_have_correct_type():
    access = create_access_token(1, {"email": "user@example.com"})
    refresh = create_refresh_token(1)

    access_payload = decode_token(access, ACCESS_TOKEN_TYPE)
    assert access_payload["sub"] == "1"
    assert access_payload["email"] == "user@example.com"
    assert access_payload["iss"] == settings.JWT_ISSUER
    assert access_payload["jti"]

    assert decode_token(refresh, REFRESH_TOKEN_TYPE)["type"] == REFRESH_TOKEN_TYPE


def test_token_type_cannot_be_confused():
    access = create_access_token(1)
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(access, REFRESH_TOKEN_TYPE)


def test_expired_token_is_rejected():
    now = datetime.now(UTC)
    expired = jwt.encode(
        {
            "sub": "1",
            "type": "access",
            "iat": now - timedelta(minutes=10),
            "exp": now - timedelta(minutes=5),
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
        },
        settings.SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(jwt.ExpiredSignatureError):
        decode_token(expired, ACCESS_TOKEN_TYPE)


def test_token_signed_with_other_key_is_rejected():
    now = datetime.now(UTC)
    foreign = jwt.encode(
        {
            "sub": "1",
            "type": "access",
            "iat": now,
            "exp": now + timedelta(minutes=5),
            "iss": settings.JWT_ISSUER,
            "aud": settings.JWT_AUDIENCE,
        },
        "a-completely-different-secret-key-value",
        algorithm=settings.JWT_ALGORITHM,
    )
    with pytest.raises(jwt.InvalidTokenError):
        decode_token(foreign)


def test_blacklist_key_does_not_contain_raw_token():
    token = create_access_token(1)
    key = token_blacklist_key(token)
    assert key.startswith("bl:")
    assert token not in key
