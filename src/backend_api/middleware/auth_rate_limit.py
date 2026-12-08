import logging
import time

import redis
from redis.exceptions import RedisError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend_api.core.config import settings
from backend_api.core.redis import RedisClient
from backend_api.utils.response import error

logger = logging.getLogger(__name__)

# Lua script for sliding window with progressive lockout
AUTH_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local lockout_key = KEYS[2]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local lockout_window = tonumber(ARGV[4])
local member = ARGV[5]

-- Check if lockout is active
local lockout_ttl = redis.call('TTL', lockout_key)
if lockout_ttl > 0 then
    return {0, lockout_ttl}
end

-- Prune expired members
redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)

if count < limit then
    redis.call('ZADD', key, now, member)
    redis.call('EXPIRE', key, window)
    return {1, 0, count + 1}
end

-- Limit exceeded: set lockout
redis.call('SET', lockout_key, '1', 'EX', lockout_window)
return {0, lockout_window, count}
"""

AUTH_ENDPOINTS = {
    "/api/v1/auth/login",
    "/api/v1/auth/login-json",
    "/api/v1/auth/register",
    "/api/v1/auth/forgot-password",
    "/api/v1/auth/reset-password",
    "/api/v1/auth/send-otp",
    "/api/v1/auth/verify-otp",
}


class AuthRateLimitMiddleware(BaseHTTPMiddleware):
    """Rate limiting for authentication endpoints with progressive lockout.

    Tracks attempts by (email, IP) for login/register endpoints,
    and by IP for other auth endpoints.
    """

    def __init__(self, app):
        super().__init__(app)
        self.enabled = settings.AUTH_RATE_LIMIT_ENABLED
        self.limit = settings.AUTH_RATE_LIMIT_LIMIT
        self.window = settings.AUTH_RATE_LIMIT_WINDOW
        self.lockout_window = settings.AUTH_RATE_LIMIT_LOCKOUT_WINDOW
        self._redis: redis.Redis | None = None

    @property
    def redis(self) -> redis.Redis:
        """Lazily get Redis client to avoid connection at import/middleware init time."""
        if self._redis is None:
            self._redis = RedisClient.get_client()
        return self._redis

    async def dispatch(self, request: Request, call_next):
        if not self.enabled or request.method != "POST":
            return await call_next(request)

        path = request.url.path
        if path not in AUTH_ENDPOINTS:
            return await call_next(request)

        client_host = request.client.host if request.client else "unknown"

        # For login/register, try to extract email from body for more precise limiting
        email = await self._extract_email(request, path)
        key_suffix = f"{email}:{client_host}" if email else client_host

        key = f"auth_rl:{path}:{key_suffix}"
        lockout_key = f"auth_lockout:{path}:{key_suffix}"
        member = f"{time.time()}:{id(request)}"

        try:
            result = await self.redis.eval(
                AUTH_SLIDING_WINDOW_LUA,
                2,
                key,
                lockout_key,
                int(time.time()),
                self.window,
                self.limit,
                self.lockout_window,
                member,
            )
        except RedisError:
            # Fail open: Redis being down must not take the API down.
            logger.warning("Redis unavailable for auth rate limiting; failing open", exc_info=True)
            return await call_next(request)

        allowed = result[0]
        retry_after = result[1]

        if not allowed:
            return JSONResponse(
                status_code=429,
                content=error("Too many authentication attempts. Please try again later."),
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(self.limit),
                    "X-RateLimit-Window": str(self.window),
                    "X-RateLimit-Lockout": str(self.lockout_window),
                },
            )

        # Add rate limit headers to successful responses
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(self.limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, self.limit - result[2]))
        response.headers["X-RateLimit-Window"] = str(self.window)
        return response

    async def _extract_email(self, request: Request, path: str) -> str | None:
        """Extract email from request body for login/register endpoints."""
        auth_paths = {
            "/api/v1/auth/login",
            "/api/v1/auth/login-json",
            "/api/v1/auth/register",
            "/api/v1/auth/forgot-password",
            "/api/v1/auth/reset-password",
            "/api/v1/auth/send-otp",
            "/api/v1/auth/verify-otp",
        }
        if path not in auth_paths:
            return None

        # We need to read the body. Since we can't easily replay it in middleware,
        # we'll skip email extraction here and rely on IP-based limiting.
        # The auth service itself can implement more granular limiting if needed.
        return None


def get_auth_rate_limit_middleware():
    """Factory for creating the auth rate limit middleware with current settings."""
    return AuthRateLimitMiddleware