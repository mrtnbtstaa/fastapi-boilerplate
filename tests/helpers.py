from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from backend_api.core.security import hash_password
from backend_api.models.user import User

# Test password that meets strength requirements:
# - >= 8 chars, uppercase, lowercase, digit, special char, not common, no sequences
PASSWORD = "Str0ngP@ssw0rd!"


async def create_user(
    db: AsyncSession,
    email: str,
    *,
    password: str = PASSWORD,
    is_superuser: bool = False,
    is_active: bool = True,
    is_verified: bool = True,
) -> User:
    user = User(
        email=email.lower(),
        full_name=email.split("@")[0],
        hashed_password=hash_password(password),
        is_active=is_active,
        is_verified=is_verified,
        is_superuser=is_superuser,
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)
    return user


async def login(client: httpx.AsyncClient, email: str, password: str = PASSWORD) -> str:
    response = await client.post(
        "/api/v1/auth/login-json", json={"email": email, "password": password}
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["access_token"]


async def auth_headers(
    client: httpx.AsyncClient, email: str, password: str = PASSWORD
) -> dict[str, str]:
    token = await login(client, email, password)
    return {"Authorization": f"Bearer {token}"}


def envelope(response: httpx.Response) -> dict[str, Any]:
    body = response.json()
    assert "success" in body
    return body
