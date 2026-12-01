from sqlalchemy import insert

from backend_api.models.role import Role, RolePermission, user_roles
from backend_api.models.user import User
from tests.helpers import PASSWORD, auth_headers, create_user, envelope


async def _role_user(db, email: str, permissions: list[str]) -> User:
    role_id = f"role-{email.split('@')[0]}"
    db.add(Role(id=role_id, name=role_id))
    await db.commit()
    for permission in permissions:
        db.add(RolePermission(role_id=role_id, permission=permission))
    await db.commit()

    user = await create_user(db, email)
    await db.execute(insert(user_roles).values(user_id=user.id, role_id=role_id))
    await db.commit()
    return user


async def test_users_require_authentication(client):
    response = await client.get("/api/v1/users")
    assert response.status_code == 401
    assert response.json()["success"] is False


async def test_users_require_permission(client, db):
    await create_user(db, "plain@example.com")

    response = await client.get(
        "/api/v1/users", headers=await auth_headers(client, "plain@example.com")
    )
    assert response.status_code == 403
    assert response.json()["errors"]["code"] == "forbidden"


async def test_superuser_can_list_and_paginate(client, db):
    await create_user(db, "admin@example.com", is_superuser=True)
    for index in range(5):
        await create_user(db, f"user{index}@example.com")
    headers = await auth_headers(client, "admin@example.com")

    response = await client.get("/api/v1/users?size=2&page=2&sort_by=id&order=asc", headers=headers)

    assert response.status_code == 200
    body = envelope(response)
    assert body["meta"]["total"] == 6
    assert body["meta"]["page"] == 2
    assert body["meta"]["has_prev"] is True
    assert body["meta"]["has_next"] is True
    assert len(body["data"]) == 2


async def test_offset_pagination_does_not_duplicate_rows_with_role_join(client, db):
    admin = await create_user(db, "admin@example.com", is_superuser=True)

    role = Role(id="multi", name="Multi")
    db.add(role)
    await db.commit()
    db.add_all(
        [
            RolePermission(role_id="multi", permission="a:read"),
            RolePermission(role_id="multi", permission="b:read"),
        ]
    )
    await db.commit()
    await db.execute(insert(user_roles).values(user_id=admin.id, role_id="multi"))
    await db.commit()

    response = await client.get(
        "/api/v1/users?size=10",
        headers=await auth_headers(client, "admin@example.com"),
    )

    assert response.status_code == 200
    body = envelope(response)
    assert body["meta"]["total"] == 1
    assert len(body["data"]) == 1


async def test_filters_and_search(client, db):
    await create_user(db, "admin@example.com", is_superuser=True)
    await create_user(db, "target@example.com")
    await create_user(db, "inactive-target@example.com", is_active=False)
    headers = await auth_headers(client, "admin@example.com")

    searched = await client.get("/api/v1/users?search=target", headers=headers)
    assert searched.status_code == 200
    assert searched.json()["meta"]["total"] == 2

    inactive = await client.get("/api/v1/users?is_active=false", headers=headers)
    assert inactive.status_code == 200
    assert inactive.json()["meta"]["total"] == 1
    assert inactive.json()["data"][0]["email"] == "inactive-target@example.com"


async def test_unknown_sort_field_falls_back_instead_of_erroring(client, db):
    await create_user(db, "admin@example.com", is_superuser=True)
    headers = await auth_headers(client, "admin@example.com")

    response = await client.get("/api/v1/users?sort_by=hashed_password", headers=headers)
    assert response.status_code == 200


async def test_cursor_pagination(client, db):
    await create_user(db, "admin@example.com", is_superuser=True)
    for index in range(5):
        await create_user(db, f"user{index}@example.com")
    headers = await auth_headers(client, "admin@example.com")

    first = await client.get("/api/v1/users?mode=cursor&size=2&order=desc", headers=headers)
    assert first.status_code == 200, first.text
    first_body = first.json()
    first_ids = {user["id"] for user in first_body["data"]}
    assert first_body["meta"]["has_next"] is True
    cursor = first_body["meta"]["next_cursor"]
    assert cursor

    second = await client.get(
        f"/api/v1/users?mode=cursor&size=2&order=desc&cursor={cursor}", headers=headers
    )
    assert second.status_code == 200, second.text
    second_ids = {user["id"] for user in second.json()["data"]}
    assert first_ids.isdisjoint(second_ids)


async def test_invalid_cursor_returns_validation_error(client, db):
    await create_user(db, "admin@example.com", is_superuser=True)
    headers = await auth_headers(client, "admin@example.com")

    response = await client.get("/api/v1/users?mode=cursor&cursor=not-a-cursor", headers=headers)
    assert response.status_code == 422
    assert response.json()["errors"]["code"] == "validation_error"


async def test_role_permission_grants_access(client, db):
    await _role_user(db, "viewer@example.com", ["users:read"])

    headers = await auth_headers(client, "viewer@example.com")
    response = await client.get("/api/v1/users", headers=headers)
    assert response.status_code == 200

    me = await client.get("/api/v1/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["data"]["permissions"] == ["users:read"]
    assert me.json()["data"]["roles"][0]["permissions"] == ["users:read"]


async def test_get_update_and_soft_delete_user(client, db):
    await create_user(db, "admin@example.com", is_superuser=True)
    target = await create_user(db, "target@example.com")
    headers = await auth_headers(client, "admin@example.com")

    fetched = await client.get(f"/api/v1/users/{target.id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["data"]["email"] == "target@example.com"

    updated = await client.patch(
        f"/api/v1/users/{target.id}",
        json={"full_name": "Updated Name"},
        headers=headers,
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["full_name"] == "Updated Name"

    deleted = await client.delete(f"/api/v1/users/{target.id}", headers=headers)
    assert deleted.status_code == 200

    missing = await client.get(f"/api/v1/users/{target.id}", headers=headers)
    assert missing.status_code == 404

    listed = await client.get("/api/v1/users?search=target", headers=headers)
    assert listed.json()["meta"]["total"] == 0


async def test_update_requires_permission(client, db):
    await create_user(db, "plain@example.com")
    target = await create_user(db, "target@example.com")

    response = await client.patch(
        f"/api/v1/users/{target.id}",
        json={"full_name": "Nope"},
        headers=await auth_headers(client, "plain@example.com"),
    )
    assert response.status_code == 403


async def test_password_is_never_serialized(client, db):
    await create_user(db, "admin@example.com", is_superuser=True)
    headers = await auth_headers(client, "admin@example.com")

    response = await client.get("/api/v1/users", headers=headers)
    assert "hashed_password" not in response.text
    assert PASSWORD not in response.text
