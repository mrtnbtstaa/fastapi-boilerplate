import pytest

from backend_api.models.user import User
from tests.helpers import PASSWORD, auth_headers, create_user, envelope


async def register(client, email="user@example.com", password=PASSWORD):
    return await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": password, "full_name": "Test User"},
    )


async def test_register_normalizes_email_and_sends_otp(client, cache):
    response = await register(client, email="User@Example.COM")

    assert response.status_code == 200, response.text
    body = envelope(response)
    assert body["data"]["email"] == "user@example.com"
    assert body["data"]["roles"] == []
    assert body["data"]["permissions"] == []
    assert "otp:verify_email:user@example.com" in cache.store


async def test_duplicate_registration_returns_conflict(client):
    assert (await register(client)).status_code == 200

    response = await register(client, email="USER@example.com")

    assert response.status_code == 409
    body = envelope(response)
    assert body["success"] is False
    assert body["errors"]["code"] == "conflict"


async def test_login_json_and_me(client):
    await register(client)

    response = await client.post(
        "/api/v1/auth/login-json",
        json={"email": "user@example.com", "password": PASSWORD},
    )
    assert response.status_code == 200
    tokens = response.json()["data"]
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] > 0

    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["data"]["email"] == "user@example.com"


async def test_login_oauth2_form(client):
    await register(client)

    response = await client.post(
        "/api/v1/auth/login",
        data={"username": "user@example.com", "password": PASSWORD},
    )
    assert response.status_code == 200
    assert response.json()["data"]["access_token"]


@pytest.mark.parametrize(
    ("payload", "status_code"),
    [
        ({"email": "invalid", "password": PASSWORD}, 422),
        ({"email": "a@b.com", "password": "short"}, 422),
        ({"password": PASSWORD}, 422),
    ],
)
async def test_register_validation(client, payload, status_code):
    response = await client.post("/api/v1/auth/register", json=payload)
    assert response.status_code == status_code
    body = envelope(response)
    assert body["success"] is False
    assert isinstance(body["errors"], list)


async def test_login_wrong_password(client):
    await register(client)

    response = await client.post(
        "/api/v1/auth/login-json",
        json={"email": "user@example.com", "password": "WrongPassword1!"},
    )
    assert response.status_code == 401
    assert response.json()["errors"]["code"] == "unauthorized"


async def test_disabled_user_cannot_login(client, db):
    await create_user(db, "disabled@example.com", is_active=False)

    response = await client.post(
        "/api/v1/auth/login-json",
        json={"email": "disabled@example.com", "password": PASSWORD},
    )
    assert response.status_code == 401


async def test_refresh_rotates_and_blacklists_old_token(client):
    await register(client)
    login = await client.post(
        "/api/v1/auth/login-json",
        json={"email": "user@example.com", "password": PASSWORD},
    )
    old_refresh = login.json()["data"]["refresh_token"]

    refreshed = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert refreshed.status_code == 200, refreshed.text
    new_tokens = refreshed.json()["data"]
    assert new_tokens["refresh_token"] != old_refresh

    reused = await client.post("/api/v1/auth/refresh", json={"refresh_token": old_refresh})
    assert reused.status_code == 401

    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {new_tokens['access_token']}"},
    )
    assert me.status_code == 200


async def test_refresh_rejects_access_token(client):
    await register(client)
    headers = await auth_headers(client, "user@example.com")
    access_token = headers["Authorization"].split(" ", 1)[1]

    response = await client.post("/api/v1/auth/refresh", json={"refresh_token": access_token})
    assert response.status_code == 401


async def test_logout_revokes_access_token(client):
    await register(client)
    login = await client.post(
        "/api/v1/auth/login-json",
        json={"email": "user@example.com", "password": PASSWORD},
    )
    tokens = login.json()["data"]

    logout = await client.post(
        "/api/v1/auth/logout",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert logout.status_code == 200

    me = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me.status_code == 401

    # Logout revokes only the access token; the refresh token stays usable.
    refreshed = await client.post(
        "/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]}
    )
    assert refreshed.status_code == 200


async def test_forgot_password_does_not_reveal_accounts(client, cache):
    response = await client.post(
        "/api/v1/auth/forgot-password", json={"email": "nobody@example.com"}
    )
    assert response.status_code == 200
    assert not any(key.startswith("pwd_reset:") for key in cache.store)


async def test_password_reset_flow(client, cache):
    await register(client)
    forgot = await client.post("/api/v1/auth/forgot-password", json={"email": "user@example.com"})
    assert forgot.status_code == 200

    reset_key = next(key for key in cache.store if key.startswith("pwd_reset:"))
    token = reset_key.split(":", 1)[1]

    new_password = "NewStr0ngP@ss!"
    reset = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": new_password},
    )
    assert reset.status_code == 200, reset.text

    old_login = await client.post(
        "/api/v1/auth/login-json",
        json={"email": "user@example.com", "password": PASSWORD},
    )
    assert old_login.status_code == 401

    new_login = await client.post(
        "/api/v1/auth/login-json",
        json={"email": "user@example.com", "password": new_password},
    )
    assert new_login.status_code == 200

    # Reset tokens are single use.
    reused = await client.post(
        "/api/v1/auth/reset-password",
        json={"token": token, "new_password": "AnotherStr0ngP@ss!"},
    )
    assert reused.status_code == 422


async def test_otp_verification_marks_user_verified(client, db, cache):
    await register(client)
    otp = cache.store["otp:verify_email:user@example.com"]

    wrong = await client.post(
        "/api/v1/auth/verify-otp",
        json={"email": "user@example.com", "otp": "000000", "purpose": "verify_email"},
    )
    if otp != "000000":
        assert wrong.status_code == 422

    verified = await client.post(
        "/api/v1/auth/verify-otp",
        json={"email": "user@example.com", "otp": otp, "purpose": "verify_email"},
    )
    assert verified.status_code == 200

    user = await db.get(User, 1)
    assert user is not None
    assert user.is_verified is True


async def test_otp_locks_after_too_many_attempts(client, cache):
    await register(client)
    otp = cache.store["otp:verify_email:user@example.com"]
    bad_otp = "111111" if otp != "111111" else "222222"

    for _ in range(5):
        response = await client.post(
            "/api/v1/auth/verify-otp",
            json={"email": "user@example.com", "otp": bad_otp, "purpose": "verify_email"},
        )
        assert response.status_code == 422

    correct = await client.post(
        "/api/v1/auth/verify-otp",
        json={"email": "user@example.com", "otp": otp, "purpose": "verify_email"},
    )
    assert correct.status_code == 422
    assert "otp:verify_email:user@example.com" not in cache.store


async def test_idempotency_key_replays_response(client):
    payload = {
        "email": "idem@example.com",
        "password": PASSWORD,
        "full_name": "Idem",
    }
    headers = {"Idempotency-Key": "register-idem-1"}

    first = await client.post("/api/v1/auth/register", json=payload, headers=headers)
    second = await client.post("/api/v1/auth/register", json=payload, headers=headers)

    assert first.status_code == 200
    assert second.status_code == 200
    assert second.headers.get("Idempotency-Replayed") == "true"
    assert first.json() == second.json()


async def test_idempotency_key_reuse_with_different_payload(client):
    headers = {"Idempotency-Key": "register-idem-2"}
    first = await client.post(
        "/api/v1/auth/register",
        json={"email": "one@example.com", "password": PASSWORD},
        headers=headers,
    )
    assert first.status_code == 200

    second = await client.post(
        "/api/v1/auth/register",
        json={"email": "two@example.com", "password": PASSWORD},
        headers=headers,
    )
    assert second.status_code == 422
    assert "different request" in second.json()["message"]
