import logging
import time
import uuid

from redis.exceptions import RedisError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

from backend_api.core.config import settings
from backend_api.core.redis import RedisClient
from backend_api.utils.response import error

logger = logging.getLogger(__name__)

# Prune expired members, count, then conditionally add the current request.
SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]

redis.call('ZREMRANGEBYSCORE', key, 0, now - window)
local count = redis.call('ZCARD', key)
if count < limit then
    redis.call('ZADD', key, now, member)
    redis.call('EXPIRE', key, window)
    return 1
end
return 0
"""

SKIP_PATHS = {"/health", "/health/live", "/health/ready", "/docs", "/redoc", "/openapi.json"}


class RateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limit: int | None = None, window: int | None = None):
        super().__init__(app)
        self.limit = limit or settings.RATE_LIMIT_LIMIT
        self.window = window or settings.RATE_LIMIT_WINDOW
        self.redis = RedisClient.get_client()

    async def dispatch(self, request: Request, call_next):
        if (
            not settings.RATE_LIMIT_ENABLED
            or request.method == "OPTIONS"
            or request.url.path in SKIP_PATHS
        ):
            return await call_next(request)

        client_host = request.client.host if request.client else "unknown"
        key = f"rl:{client_host}:{request.url.path}"
        member = f"{time.time()}:{uuid.uuid4().hex[:8]}"
        try:
            allowed = await self.redis.eval(
                SLIDING_WINDOW_LUA,
                1,
                key,
                int(time.time()),
                self.window,
                self.limit,
                member,
            )
        except RedisError:
            # Fail open: Redis being down must not take the API down.
            logger.warning("Redis unavailable for rate limiting; failing open", exc_info=True)
            return await call_next(request)

        if not allowed:
            return JSONResponse(
                status_code=429,
                content=error("Rate limit exceeded"),
                headers={
                    "Retry-After": str(self.window),
                    "X-RateLimit-Limit": str(self.limit),
                    "X-RateLimit-Window": str(self.window),
                },
            )
        return await call_next(request)
