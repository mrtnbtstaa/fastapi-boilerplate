from typing import Any

from backend_api.exceptions.http_exceptions import NotFoundError, ValidationError
from backend_api.models.user import User
from backend_api.repositories.user import UserRepository
from backend_api.schemas.user import UserUpdate
from backend_api.utils.pagination import build_cursor_meta, build_offset_meta


class UserService:
    def __init__(self, repo: UserRepository):
        self.repo = repo

    async def get(self, user_id: int) -> User:
        user = await self.repo.get_by_id(user_id)
        if user is None:
            raise NotFoundError("User not found")
        return user

    async def list_offset(
        self,
        page: int,
        size: int,
        search: str | None,
        filters: dict[str, Any],
        sort_by: str | None,
        order: str,
    ) -> tuple[list[User], dict[str, Any]]:
        items, total = await self.repo.paginate_offset(
            page=page,
            size=size,
            filters=filters,
            search=search,
            sort_by=sort_by,
            order=order,
        )
        return items, build_offset_meta(page, size, total)

    async def list_cursor(
        self,
        cursor: str | None,
        size: int,
        search: str | None,
        filters: dict[str, Any],
        order: str,
    ) -> tuple[list[User], dict[str, Any]]:
        try:
            items, next_cursor = await self.repo.paginate_cursor(
                cursor=cursor,
                size=size,
                filters=filters,
                search=search,
                order=order,
            )
        except ValueError as exc:
            raise ValidationError(str(exc)) from exc
        return items, build_cursor_meta(next_cursor, size, len(items))

    async def update(self, user_id: int, data: UserUpdate) -> User:
        user = await self.get(user_id)
        values = data.model_dump(exclude_unset=True)
        updated = await self.repo.update(user, **values)
        # refresh() expires relationships; re-fetch with eager loading.
        return await self.repo.get_by_id(updated.id) or updated

    async def delete(self, user_id: int) -> None:
        user = await self.get(user_id)
        await self.repo.delete(user)
