import logging
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordBearer
from jwt import InvalidTokenError
from redis.exceptions import RedisError
from sqlalchemy.ext.asyncio import AsyncSession

from backend_api.core.config import settings
from backend_api.core.database import get_db
from backend_api.core.redis import CacheService, get_cache
from backend_api.core.security import ACCESS_TOKEN_TYPE, decode_token, token_blacklist_key
from backend_api.exceptions.http_exceptions import ForbiddenError
from backend_api.models.user import User
from backend_api.repositories.user import UserRepository

logger = logging.getLogger(__name__)

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_PREFIX}/auth/login")

DBSession = Annotated[AsyncSession, Depends(get_db)]
Cache = Annotated[CacheService, Depends(get_cache)]


def _credentials_exception() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _is_blacklisted(cache: CacheService, token: str) -> bool:
    try:
        return await cache.exists(token_blacklist_key(token))
    except RedisError:
        # Availability over strict revocation: an unreachable Redis must not
        # take the whole API down. Log it so the outage is visible.
        logger.warning("Redis unavailable while checking token blacklist", exc_info=True)
        return False


async def get_current_user(
    db: DBSession,
    cache: Cache,
    token: Annotated[str, Depends(oauth2_scheme)],
) -> User:
    if await _is_blacklisted(cache, token):
        raise _credentials_exception()

    try:
        payload = decode_token(token, expected_type=ACCESS_TOKEN_TYPE)
        user_id = int(payload["sub"])
    except (InvalidTokenError, KeyError, TypeError, ValueError):
        raise _credentials_exception() from None

    user = await UserRepository(db).get_by_id(user_id)
    if user is None or not user.is_active:
        raise _credentials_exception()
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


def require_permission(permission: str):
    """Dependency factory guarding an endpoint with a permission check.

    Usage:
        @router.get("/x", dependencies=[Depends(require_permission("users:read"))])
        async def endpoint(user: User = Depends(require_permission("users:read"))): ...
    """

    async def _guard(current_user: CurrentUser) -> User:
        if current_user.is_superuser:
            return current_user
        permissions = current_user.permissions
        if permission not in permissions and "*" not in permissions:
            raise ForbiddenError(f"Missing permission: {permission}")
        return current_user

    return _guard


async def check_user_access(
    request: Request,
    current_user: CurrentUser,
    permission: str = "users:read",
) -> User:
    """Check if current user can access target user's resource.

    Allows access if:
    - Current user is the target user (ownership)
    - Current user has the specified permission
    - Current user is a superuser

    Extracts the target user_id from path parameters (user_id).
    """
    if current_user.is_superuser:
        return current_user

    # Extract target user_id from path parameters
    target_user_id = request.path_params.get("user_id")
    if target_user_id is None:
        # No user_id in path - this might be a list endpoint
        # Fall back to permission check only
        permissions = current_user.permissions
        if permission in permissions or "*" in permissions:
            return current_user
        raise ForbiddenError(f"Missing permission: {permission}")

    target_user_id = int(target_user_id)

    # Allow access to own resources
    if current_user.id == target_user_id:
        return current_user

    # Check for explicit permission
    permissions = current_user.permissions
    if permission in permissions or "*" in permissions:
        return current_user

    raise ForbiddenError(f"Access denied: insufficient permissions to access user {target_user_id}")
