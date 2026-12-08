from typing import Annotated

from fastapi import APIRouter, Depends, Query

from backend_api.core.dependencies import (
    CurrentUser,
    DBSession,
    check_user_access,
    require_permission,
)
from backend_api.models.user import User
from backend_api.repositories.user import UserRepository
from backend_api.schemas.user import UserRead, UserUpdate
from backend_api.services.user_service import UserService
from backend_api.utils.response import success

router = APIRouter(prefix="/users", tags=["Users"])

ReadUser = Annotated[User, Depends(require_permission("users:read"))]
UpdateUser = Annotated[User, Depends(require_permission("users:update"))]
DeleteUser = Annotated[User, Depends(require_permission("users:delete"))]


def get_service(db: DBSession) -> UserService:
    return UserService(UserRepository(db))


@router.get("")
async def list_users(
    db: DBSession,
    _: ReadUser,
    mode: str = Query("offset", pattern="^(offset|cursor)$"),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    cursor: str | None = Query(None, max_length=512),
    search: str | None = Query(None, max_length=100),
    is_active: bool | None = None,
    is_superuser: bool | None = None,
    sort_by: str | None = Query(None, max_length=50),
    order: str = Query("desc", pattern="^(asc|desc)$"),
):
    service = get_service(db)
    filters = {"is_active": is_active, "is_superuser": is_superuser}
    if mode == "cursor":
        items, meta = await service.list_cursor(cursor, size, search, filters, order)
    else:
        items, meta = await service.list_offset(page, size, search, filters, sort_by, order)

    data = [UserRead.model_validate(user).model_dump() for user in items]
    return success(data, meta=meta)


@router.get("/me")
async def get_me(current_user: CurrentUser):
    return success(UserRead.model_validate(current_user).model_dump())


@router.get("/{user_id}")
async def get_user(
    user_id: int,
    db: DBSession,
    current_user: Annotated[User, Depends(check_user_access)],
):
    service = get_service(db)
    user = await service.get(user_id)
    return success(UserRead.model_validate(user).model_dump())


@router.patch("/{user_id}")
async def update_user(
    user_id: int,
    payload: UserUpdate,
    db: DBSession,
    current_user: Annotated[User, Depends(check_user_access)],
):
    service = get_service(db)
    user = await service.update(user_id, payload)
    return success(UserRead.model_validate(user).model_dump(), "Updated")


@router.delete("/{user_id}")
async def delete_user(
    user_id: int,
    db: DBSession,
    current_user: Annotated[User, Depends(check_user_access)],
):
    service = get_service(db)
    await service.delete(user_id)
    return success(None, "Deleted")
