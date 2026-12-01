from backend_api.cli import create_superuser, seed_roles
from tests.helpers import PASSWORD, auth_headers


async def test_seed_roles_and_create_superuser(client):
    await seed_roles()
    exit_code = await create_superuser("Root@Example.com", PASSWORD, "Root User", role="admin")
    assert exit_code == 0

    headers = await auth_headers(client, "root@example.com")
    me = await client.get("/api/v1/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["data"]["email"] == "root@example.com"
    assert me.json()["data"]["is_superuser"] is True
    assert me.json()["data"]["roles"][0]["id"] == "admin"

    listed = await client.get("/api/v1/users", headers=headers)
    assert listed.status_code == 200


async def test_create_superuser_is_idempotent(client):
    assert await create_superuser("dup@example.com", PASSWORD, None, None) == 0
    assert await create_superuser("dup@example.com", PASSWORD, None, None) == 1


async def test_create_superuser_rejects_unknown_role(client):
    assert await create_superuser("norole@example.com", PASSWORD, None, "missing") == 1
