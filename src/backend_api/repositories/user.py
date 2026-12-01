from typing import ClassVar

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from backend_api.models.user import User
from backend_api.repositories.base import BaseRepository


class UserRepository(BaseRepository[User]):
    model = User
    soft_delete = True
    filterable_fields = ("is_active", "is_superuser")
    searchable_fields = ("email", "full_name", "roles.name")
    sortable_fields = ("id", "email", "created_at")
    default_sort = "created_at"
    # Cursor pagination uses the primary key: unique, stable and portable.
    # (SQLite stores timestamps with varying precision, which breaks tuple seeks.)
    cursor_field = "id"
    joins: ClassVar[dict[str, str]] = {"roles": "outer"}  # LEFT JOIN so roleless users list

    def __init__(self, db: AsyncSession):
        super().__init__(db)

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(User).where(func.lower(User.email) == email.strip().lower())
        if self.soft_delete:
            stmt = stmt.where(User.deleted_at.is_(None))
        return (await self.db.execute(stmt)).unique().scalar_one_or_none()
