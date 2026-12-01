import json
from typing import Any

import redis.asyncio as redis

from backend_api.core.config import settings


class RedisClient:
    _client: redis.Redis | None = None

    @classmethod
    def get_client(cls) -> redis.Redis:
        if cls._client is None:
            cls._client = redis.from_url(
                settings.REDIS_URL, encoding="utf-8", decode_responses=True
            )
        return cls._client

    @classmethod
    async def close(cls) -> None:
        if cls._client is not None:
            # redis-py >= 5 renamed close() to aclose().
            close = getattr(cls._client, "aclose", None) or cls._client.close
            await close()
            cls._client = None


class CacheService:
    def __init__(self) -> None:
        self.redis = RedisClient.get_client()

    async def get(self, key: str) -> Any | None:
        value = await self.redis.get(key)
        if value is None:
            return None
        try:
            return json.loads(value)
        except (TypeError, json.JSONDecodeError):
            return value

    async def set(self, key: str, value: Any, ttl: int = 300) -> None:
        await self.redis.set(key, json.dumps(value, default=str), ex=ttl)

    async def delete(self, key: str) -> None:
        await self.redis.delete(key)

    async def delete_pattern(self, pattern: str) -> None:
        async for key in self.redis.scan_iter(match=pattern, count=100):
            await self.redis.delete(key)

    async def exists(self, key: str) -> bool:
        return bool(await self.redis.exists(key))


def get_cache() -> CacheService:
    return CacheService()
