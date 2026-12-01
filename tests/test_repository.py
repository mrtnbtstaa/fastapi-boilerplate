from sqlalchemy import insert

from backend_api.models.role import Role, RolePermission, user_roles
from backend_api.repositories.user import UserRepository
from tests.helpers import create_user


async def test_soft_deleted_user_is_hidden(db):
    user = await create_user(db, "soft@example.com")
    repo = UserRepository(db)

    assert await repo.get_by_id(user.id) is not None

    await repo.delete(user)
    await db.commit()

    assert await repo.get_by_id(user.id) is None
    assert await repo.get_by_email("soft@example.com") is None


async def test_offset_total_is_distinct_with_role_join(db):
    user = await create_user(db, "roles@example.com")
    db.add(Role(id="r1", name="R1"))
    await db.commit()
    db.add_all(
        [
            RolePermission(role_id="r1", permission="a:read"),
            RolePermission(role_id="r1", permission="b:read"),
        ]
    )
    await db.commit()
    await db.execute(insert(user_roles).values(user_id=user.id, role_id="r1"))
    await db.commit()

    repo = UserRepository(db)
    items, total = await repo.paginate_offset(size=10)

    assert total == 1
    assert [item.id for item in items] == [user.id]


async def test_unknown_filter_is_ignored(db):
    await create_user(db, "filter@example.com")
    repo = UserRepository(db)

    items, total = await repo.paginate_offset(filters={"not_a_column": "value"})
    assert total == 1
    assert len(items) == 1


async def test_search_matches_related_role_name(db):
    user = await create_user(db, "search@example.com")
    db.add(Role(id="admin", name="admin"))
    await db.commit()
    await db.execute(insert(user_roles).values(user_id=user.id, role_id="admin"))
    await db.commit()

    repo = UserRepository(db)
    items, total = await repo.paginate_offset(search="admin")

    assert total == 1
    assert items[0].id == user.id


async def test_cursor_pagination_returns_non_overlapping_pages(db):
    for index in range(5):
        await create_user(db, f"cursor{index}@example.com")

    repo = UserRepository(db)
    first, cursor = await repo.paginate_cursor(size=2, order="desc")
    assert len(first) == 2
    assert cursor

    second, cursor2 = await repo.paginate_cursor(size=2, order="desc", cursor=cursor)
    assert len(second) == 2
    assert {user.id for user in first}.isdisjoint({user.id for user in second})
    assert cursor2


async def test_malformed_cursor_raises_value_error(db):
    repo = UserRepository(db)

    try:
        await repo.paginate_cursor(cursor="garbage", size=2)
    except ValueError as exc:
        assert "cursor" in str(exc).lower()
    else:  # pragma: no cover - defensive
        raise AssertionError("Expected ValueError for a malformed cursor")
